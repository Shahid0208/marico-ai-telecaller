"""One phone call: retailer context + order state + everything the call records.

Both conversation engines (rule-based and Claude) act on the call ONLY through
these methods, so every side effect is validated and logged identically.
"""
from __future__ import annotations

import uuid

from .data import Data, get_data
from .i18n import HINDI_FALLBACK
from .logic import call_plan, recommendations
from .order import CallRecord, OrderState, Result, build_order, new_call_record, persist

SURNAMES = {"sharma", "gupta", "patel", "kumar", "agarwal", "agrawal", "jain", "shah", "reddy", "nair", "iyer",
            "das", "singh", "verma", "yadav", "mishra", "khan", "mohammed", "pillai", "rao", "naidu", "joshi",
            "mehta", "desai", "bose", "ghosh", "sen", "banerjee", "mukherjee", "menon", "shetty", "goud"}


class DoNotCallError(Exception):
    pass


class CallSession:
    def __init__(self, retailer_id: str, mode: str = "rule", data: Data | None = None, persist_outputs: bool = True):
        self.data = data or get_data()
        if retailer_id not in self.data.retailers:
            raise KeyError(f"unknown retailer {retailer_id}")
        self.retailer = self.data.retailers[retailer_id]
        if self.retailer.do_not_call:
            raise DoNotCallError(f"{retailer_id} is flagged do-not-call; the call is blocked before dialling")
        self.session_id = uuid.uuid4().hex
        self.record: CallRecord = new_call_record(self.retailer, mode)
        self.order = OrderState(self.data, self.retailer)
        self.lang = "hi" if self.retailer.language in HINDI_FALLBACK else "en"
        self.verified = False
        self.ended = False
        self.persist_outputs = persist_outputs

    # ------------------------------------------------------------ helpers
    @property
    def addr(self) -> str:
        first = self.retailer.name.split()[0]
        if first.lower() in SURNAMES:
            return f"{first} ji"
        return "sir"

    def event(self, msg: str):
        self.record.events.append(msg)

    def log_turn(self, who: str, text: str, **extra):
        self.record.transcript.append({"who": who, "text": text, **extra})

    def context(self) -> dict:
        """Retailer context. Purchase history is only released after identity is verified (privacy, CS15)."""
        r = self.retailer
        base = {"retailer_id": r.retailer_id, "store_name": r.name, "city": r.city, "preferred_language": r.language,
                "distributor_id": r.distributor_id, "identity_verified": self.verified}
        if not self.verified:
            return base
        hist = self.data.retailer_history(r.retailer_id)
        base.update({
            "outlet_type": r.outlet_type, "segment": r.segment, "preferred_brands": r.preferred_brands,
            "order_cycle_days": r.frequency_days, "typical_order_value_inr": r.typical_order_value,
            "preferred_call_window": r.call_window,
            "purchase_history": [
                {"sku_id": s, "item": self.data.products[s].label, "last_qty": h.last_qty, "prev_qty": h.prev_qty,
                 "avg_monthly_qty": h.avg_monthly, "days_since_last_order": h.days_since,
                 "distributor_stock": self.data.available(r.distributor_id, s)}
                for s, h in sorted(hist.items(), key=lambda kv: kv[1].days_since, reverse=True)],
            "recommendations": [vars(x) for x in recommendations(r.retailer_id, self.data)],
        })
        return base

    def plan_row(self):
        return next(x for x in call_plan(self.data) if x.retailer_id == self.retailer.retailer_id)

    # ------------------------------------------------------------ actions
    def verify(self, confirmed: bool):
        self.verified = confirmed
        self.event(f"IDENTITY {'VERIFIED' if confirmed else 'NOT CONFIRMED'}")

    def set_item(self, sku_id: str, qty: int) -> Result:
        res = self.order.set_item(sku_id, qty)
        self.event(f"set_item {sku_id} x{qty} -> {res.code}")
        return res

    def remove_item(self, sku_id: str) -> Result:
        res = self.order.remove(sku_id)
        self.event(f"remove_item {sku_id} -> {res.code}")
        return res

    def read_back(self) -> dict:
        self.order.mark_read_back()
        self.event("READ_BACK")
        return {"lines": self.order.summary(), "order_value": self.order.total}

    def confirm(self) -> Result:
        res = self.order.confirm()
        self.event(f"confirm -> {res.code}")
        if res.ok:
            self.record.order = build_order(self.record, self.order)
            self.record.outcome = "ORDER_PLACED"
            if self.persist_outputs:  # live runs reserve stock; unit tests keep the pristine snapshot
                for line in self.order.lines.values():
                    self.data.reserve(self.retailer.distributor_id, line.sku_id, line.qty)
                self.event("STOCK reserved for confirmed lines")
        return res

    def callback(self, when: str | None, reason: str):
        cb = {"type": "CALLBACK", "requested_time": when or f"preferred window {self.retailer.call_window}",
              "reason": reason, "assigned_to": "AI_AGENT"}
        self.record.callbacks.append(cb)
        self.event(f"CALLBACK scheduled: {cb['requested_time']} ({reason})")
        return cb

    def escalate(self, reason: str, detail: str = "", priority: str = "normal"):
        esc = {"type": "HUMAN_ESCALATION", "reason": reason, "detail": detail, "priority": priority,
               "assigned_to": f"SALES_REP_{self.retailer.distributor_id}",
               "callback_window": self.retailer.call_window}
        self.record.escalations.append(esc)
        self.event(f"ESCALATED to human: {reason}")
        return esc

    def complaint(self, detail: str):
        cid = "CMP-" + uuid.uuid4().hex[:6].upper()
        self.record.complaints.append({"complaint_id": cid, "detail": detail, "status": "OPEN"})
        self.escalate("previous_order_complaint", detail, priority="high")
        return cid

    def insight(self, detail: str, kind: str = "market"):
        if any(i["detail"] == detail for i in self.record.insights):
            return
        self.record.insights.append({"type": kind, "detail": detail})
        self.event(f"INSIGHT logged: {detail[:60]}")

    def set_dnc(self):
        self.record.do_not_call = True
        self.event("DO_NOT_CALL flag recorded")

    def end(self, outcome: str | None = None):
        if self.ended:
            return
        if outcome and self.record.outcome != "ORDER_PLACED":
            self.record.outcome = outcome
        if self.record.outcome == "IN_PROGRESS":
            self.record.outcome = "NO_ORDER"
        self.ended = True
        self.event(f"CALL ENDED: {self.record.outcome}")
        if self.persist_outputs:
            persist(self.record)

    def state(self) -> dict:
        return {"session_id": self.session_id, "call_id": self.record.call_id, "lang": self.lang,
                "verified": self.verified, "ended": self.ended, "outcome": self.record.outcome,
                "cart": self.order.summary(), "cart_value": self.order.total, "order": self.record.order,
                "callbacks": self.record.callbacks, "escalations": self.record.escalations,
                "complaints": self.record.complaints, "insights": self.record.insights,
                "do_not_call": self.record.do_not_call, "events": self.record.events[-40:],
                "context": self.context()}
