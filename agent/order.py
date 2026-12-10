"""Order state + guardrails, and the structured records the call produces.

This is the single place where business rules are *enforced*. Both the
rule-based dialogue engine and the Claude tool-use agent go through it, so an
LLM mistake cannot put an out-of-stock SKU, an over-stock quantity, an unknown
SKU or an unconfirmed order into the distributor's system.
"""
from __future__ import annotations

import csv
import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime

from .data import ROOT, Data, Retailer

OUT_DIR = os.environ.get("MARICO_OUT", os.path.join(ROOT, "outputs"))


@dataclass
class Line:
    sku_id: str
    label: str
    qty: int
    unit: str
    price: int

    @property
    def value(self) -> int:
        return self.qty * self.price


@dataclass
class Result:
    ok: bool
    code: str            # OK | UNKNOWN_SKU | OUT_OF_STOCK | EXCEEDS_STOCK | BAD_QTY | BELOW_MOQ | NOT_IN_ORDER ...
    message: str
    available: int | None = None
    alternative: str | None = None

    def to_dict(self):
        return asdict(self)


class OrderState:
    def __init__(self, data: Data, retailer: Retailer):
        self.data = data
        self.retailer = retailer
        self.lines: dict[str, Line] = {}
        self.read_back_done = False   # confirmation is only valid after a full read-back
        self.confirmed = False
        self.audit: list[str] = []

    # ---------------------------------------------------------------- checks
    def check(self, sku_id: str, qty: int) -> Result:
        p = self.data.products.get(sku_id)
        if not p:
            return Result(False, "UNKNOWN_SKU", f"SKU {sku_id} is not in the catalogue")
        if not isinstance(qty, int) or qty <= 0:
            return Result(False, "BAD_QTY", "quantity must be a positive whole number of selling units")
        if qty < p.moq:
            return Result(False, "BELOW_MOQ", f"minimum order is {p.moq}")
        avail = self.data.available(self.retailer.distributor_id, sku_id)
        if avail <= 0:
            return Result(False, "OUT_OF_STOCK", f"{p.label} is out of stock at {self.retailer.distributor_id}",
                          available=0, alternative=self.alternative(sku_id))
        if qty > avail:
            return Result(False, "EXCEEDS_STOCK", f"only {avail} units of {p.label} available", available=avail)
        return Result(True, "OK", "ok", available=avail)

    def alternative(self, sku_id: str) -> str | None:
        """Closest in-stock substitute: same product line other pack, else same brand+category."""
        p = self.data.products[sku_id]
        did = self.retailer.distributor_id
        same_line = [q for q in self.data.products.values()
                     if q.sku_id != sku_id and q.name == p.name and self.data.available(did, q.sku_id) > 0]
        same_cat = [q for q in self.data.products.values()
                    if q.sku_id != sku_id and q.brand == p.brand and q.category == p.category
                    and self.data.available(did, q.sku_id) > 0]
        same_pack = [q for q in same_cat if q.pack == p.pack]
        pick = (same_line or same_pack or same_cat or [None])[0]
        return pick.sku_id if pick else None

    # --------------------------------------------------------------- mutations
    def set_item(self, sku_id: str, qty: int) -> Result:
        res = self.check(sku_id, qty)
        if not res.ok:
            self.audit.append(f"REJECTED {sku_id} x{qty}: {res.code}")
            return res
        p = self.data.products[sku_id]
        before = self.lines.get(sku_id)
        self.lines[sku_id] = Line(sku_id, p.label, qty, p.unit, p.price)
        self.read_back_done = False  # any change invalidates a previous read-back
        self.audit.append(f"{'UPDATED' if before else 'ADDED'} {sku_id} x{qty}")
        return Result(True, "OK", f"{p.label}: {qty}", available=res.available)

    def remove(self, sku_id: str) -> Result:
        if sku_id not in self.lines:
            return Result(False, "NOT_IN_ORDER", "that item is not in the order")
        del self.lines[sku_id]
        self.read_back_done = False
        self.audit.append(f"REMOVED {sku_id}")
        return Result(True, "OK", "removed")

    @property
    def total(self) -> int:
        return sum(l.value for l in self.lines.values())

    def summary(self) -> list[dict]:
        return [{"sku_id": l.sku_id, "item": l.label, "qty": l.qty, "unit": l.unit, "unit_price": l.price,
                 "value": l.value} for l in self.lines.values()]

    def mark_read_back(self):
        self.read_back_done = True

    def confirm(self) -> Result:
        if not self.lines:
            return Result(False, "EMPTY", "no items in the order")
        if not self.read_back_done:
            return Result(False, "NOT_READ_BACK", "read the full order back to the retailer before confirming")
        # re-validate against stock at commit time
        for l in self.lines.values():
            res = self.check(l.sku_id, l.qty)
            if not res.ok:
                return res
        self.confirmed = True
        self.audit.append("CONFIRMED")
        return Result(True, "OK", "confirmed")


# ------------------------------------------------------------------ outputs
@dataclass
class CallRecord:
    """Everything one call produces. `order` is the OMS-ready payload."""
    call_id: str
    retailer_id: str
    distributor_id: str
    started_at: str
    mode: str
    language: str
    outcome: str = "IN_PROGRESS"  # ORDER_PLACED | NO_ORDER | CALLBACK | ESCALATED | DO_NOT_CALL | WRONG_PERSON ...
    order: dict | None = None
    callbacks: list[dict] = field(default_factory=list)
    escalations: list[dict] = field(default_factory=list)
    complaints: list[dict] = field(default_factory=list)
    insights: list[dict] = field(default_factory=list)
    do_not_call: bool = False
    transcript: list[dict] = field(default_factory=list)
    events: list[str] = field(default_factory=list)


def new_call_record(retailer: Retailer, mode: str) -> CallRecord:
    return CallRecord(call_id="CALL-" + uuid.uuid4().hex[:8].upper(), retailer_id=retailer.retailer_id,
                      distributor_id=retailer.distributor_id, started_at=_now(), mode=mode,
                      language=retailer.language)


def build_order(rec: CallRecord, state: OrderState) -> dict:
    return {
        "order_id": "ORD-" + uuid.uuid4().hex[:10].upper(),
        "call_id": rec.call_id,
        "retailer_id": state.retailer.retailer_id,
        "retailer_name": state.retailer.name,
        "distributor_id": state.retailer.distributor_id,
        "channel": "AI_TELECALL",
        "created_at": _now(),
        "currency": "INR",
        "price_basis": "Distributor_Billing_Price_INR",
        "stock_snapshot_date": next(iter(state.data.stock.values())).updated,
        "lines": state.summary(),
        "order_value": state.total,
        "confirmation_status": "CONFIRMED_BY_RETAILER",
    }


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def persist(rec: CallRecord) -> None:
    """Append the call outputs to JSONL/CSV files (stand-in for OMS/CRM APIs)."""
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, "calls.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(asdict(rec), ensure_ascii=False) + "\n")
    if rec.order:
        path = os.path.join(OUT_DIR, "orders.csv")
        new = not os.path.exists(path)
        with open(path, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["order_id", "call_id", "created_at", "retailer_id", "distributor_id", "sku_id", "item",
                            "qty", "unit", "unit_price_inr", "line_value_inr", "order_value_inr",
                            "confirmation_status"])
            o = rec.order
            for l in o["lines"]:
                w.writerow([o["order_id"], o["call_id"], o["created_at"], o["retailer_id"], o["distributor_id"],
                            l["sku_id"], l["item"], l["qty"], l["unit"], l["unit_price"], l["value"],
                            o["order_value"], o["confirmation_status"]])
    for kind in ("callbacks", "escalations", "complaints", "insights"):
        items = getattr(rec, kind)
        if items:
            with open(os.path.join(OUT_DIR, f"{kind}.jsonl"), "a", encoding="utf-8") as f:
                for it in items:
                    f.write(json.dumps({"call_id": rec.call_id, "retailer_id": rec.retailer_id, **it},
                                       ensure_ascii=False) + "\n")
    if rec.do_not_call:
        with open(os.path.join(OUT_DIR, "do_not_call.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"retailer_id": rec.retailer_id, "call_id": rec.call_id, "at": _now()}) + "\n")
