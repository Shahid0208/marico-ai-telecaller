"""Deterministic dialogue manager (offline mode).

Runs the full call without any external API so the prototype always works,
and acts as the reference implementation of the business rules that the
Claude agent is held to. Flow:

  VERIFY identity -> PITCH (history-based) -> TAKE ORDER (clarify / validate)
  -> one CROSS-SELL -> READ BACK -> explicit CONFIRM -> structured order

Exceptions (busy, not interested, DNC, complaint, discount, human request,
wrong person, stocked-up/competitor insight, unclear speech) are checked on
every turn before order parsing.
"""
from __future__ import annotations

import re

from .i18n import NATIVE_GREETING, HINDI_FALLBACK, SPEECH_CODES, join, t
from .logic import cross_sell, recommendations, suggested_quantity
from .nlu import LINES, Mention, callback_time, detect_language, intents, normalise, parse_mentions
from .session import CallSession

LOW_CONFIDENCE = 0.6
MAX_FAILS = 3
LINE_NAMES = {
    "P001": "Parachute Coconut Oil", "P017": "Nihar Naturals Coconut Oil", "P006": "Saffola Gold",
    "P009": "Saffola Oats", "P012": "Livon Serum", "P014": "Set Wet",
}


class RuleAgent:
    def __init__(self, session: CallSession):
        self.s = session
        self.d = session.data
        self.pending: dict | None = None
        self.queue: list[Mention] = []
        self.deferred: list[dict] = []   # questions interrupted by a new product mention, re-asked later
        self.context_line: list[str] | None = None
        self.focus_sku: str | None = None
        self.cross_sell_done = False
        self.fails = 0
        self.lang_locked = False
        self.last_reply = ""
        self.speech: list[dict] = []

    # ------------------------------------------------------------ utilities
    @property
    def L(self) -> str:
        return self.s.lang

    def T(self, key, **kw) -> str:
        kw.setdefault("addr", self.s.addr)
        return t(key, self.L, **kw)

    def qty_text(self, sku: str, qty: int) -> str:
        p = self.d.products[sku]
        unit = {"piece": "pieces" if qty != 1 else "piece", "sachet": "sachets" if qty != 1 else "sachet",
                "1-litre pack": "packs" if qty != 1 else "pack",
                "5-litre pack": "packs" if qty != 1 else "pack"}.get(p.unit, p.unit)
        if self.L == "hi":
            return f"{p.label} ke {qty} {unit}"
        return f"{qty} {unit} of {p.label}"

    def cart_text(self) -> str:
        return join([self.qty_text(l.sku_id, l.qty) for l in self.s.order.lines.values()], self.L)

    def say(self, text: str) -> str:
        text = text.strip()
        text = text[:1].upper() + text[1:]
        self.last_reply = text
        self.speech.append({"text": text, "lang": SPEECH_CODES[self.L]})
        return text

    # ------------------------------------------------------------ call start
    def start(self) -> str:
        r = self.s.retailer
        parts = []
        if r.language in NATIVE_GREETING:
            parts.append(NATIVE_GREETING[r.language])
            self.speech.append({"text": NATIVE_GREETING[r.language], "lang": SPEECH_CODES[r.language]})
        msg = self.T("open", dist=r.distributor_id, store=r.name)
        if r.language not in HINDI_FALLBACK:
            msg += " " + t("open_lang_offer", "en")
        parts.append(msg)
        self.s.event(f"CALL STARTED to {r.retailer_id} ({r.language}); rule engine")
        self.s.log_turn("agent", " ".join(parts))
        self.speech.append({"text": msg, "lang": SPEECH_CODES[self.L]})
        self.last_reply = " ".join(parts)
        return self.last_reply

    # ------------------------------------------------------------ main turn
    def turn(self, text: str, confidence: float = 1.0) -> str:
        self.speech = []
        self.s.log_turn("retailer", text, confidence=confidence)
        if self.s.ended:
            return self.say(self.T("goodbye"))
        reply = self._turn(text, confidence)
        self.s.log_turn("agent", reply)
        return reply

    def _turn(self, text: str, confidence: float) -> str:
        lang = detect_language(text)
        switched = False
        if lang and lang != self.s.lang:
            self.s.lang = lang
            switched = True
            self.s.event(f"LANGUAGE switched to {'Hindi' if lang == 'hi' else 'English'}")
        prefix = ""
        if switched and len(normalise(text).split()) <= 6 and ("english" in text.lower() or "hindi" in text.lower()):
            prefix = self.T("lang_switched") + " "

        it = intents(text)
        mentions = parse_mentions(text, self.d, self.context_line)

        # ---- unclear speech: never act on low-confidence order content (CS18)
        if self.pending and self.pending["type"] == "low_conf":
            p = self.pending
            if "yes" in it and not mentions:
                self.pending = None
                return self._turn(p["text"], 1.0)
            if "no" in it and not mentions:
                self.pending = None
                return self.say(self.T("low_conf_retry"))
            self.pending = None
        if confidence < LOW_CONFIDENCE and any(m.qty is not None or m.skus for m in mentions):
            heard = join([self._describe(m) for m in mentions], self.L)
            self.pending = {"type": "low_conf", "text": text}
            self.s.event(f"LOW ASR CONFIDENCE ({confidence:.2f}) - asked to confirm '{heard}'")
            return self.say(prefix + self.T("low_conf", heard=heard))

        # ---- hard stops
        if "dnc" in it:
            self.s.set_dnc()
            self.s.end("DO_NOT_CALL")
            return self.say(self.T("dnc"))
        if "wrong_person" in it or (not self.s.verified and "no" in it and "busy" not in it
                                    and not mentions and "yes" not in it):
            self.s.verify(False)
            self.s.end("WRONG_PERSON")
            return self.say(self.T("wrong_person"))
        if "human" in it:
            self.s.escalate("retailer_requested_human", text)
            self.s.callback(None, "human sales rep requested")
            self.s.end("ESCALATED")
            return self.say(self.T("human", when=self._window_text()))
        if "busy" in it and not mentions and (not self.pending or "call" in normalise(text)
                                              or callback_time(text)):
            when = callback_time(text)
            self.s.callback(when, "retailer busy")
            if self.s.order.lines:
                self.s.insight(f"partial order not placed (retailer busy): {self.cart_text()}", "partial_order")
            self.s.end("CALLBACK")
            return self.say(self.T("busy", when=self._when_text(when)))

        # ---- identity
        if not self.s.verified:
            self.s.verify(True)
            if not mentions and not (it & {"complaint", "discount", "stocked", "competitor", "not_interested",
                                          "suggest"}):
                return self.say(prefix + self._pitch())

        # ---- other exceptions
        if "complaint" in it:
            cid = self.s.complaint(text)
            self.pending = {"type": "complaint_continue"}
            return self.say(prefix + self.T("complaint", cid=cid))
        if ("stocked" in it or "competitor" in it) and not any(m.qty for m in mentions):
            self.s.insight(text, "competitor_or_stock_signal")
            self.pending = {"type": "insight_callback"}
            return self.say(prefix + self.T("insight"))
        if "discount" in it:
            price = ""
            sku = (mentions[0].skus[0] if mentions and len(mentions[0].skus) == 1 else
                   self.focus_sku or (next(iter(self.s.order.lines)) if self.s.order.lines else None))
            if sku:
                p = self.d.products[sku]
                price = self.T("discount_price", item=p.label, price=p.price, mrp=p.mrp)
            self.s.insight(f"discount requested: {text}", "discount_request")
            self.pending = {"type": "discount_escalate"}
            return self.say(prefix + self.T("discount", price=price))
        if "hold" in it and not mentions:
            return self.say(self.T("hold"))
        if "repeat" in it and not mentions:
            if self.s.order.lines:
                return self.say(self.T("repeat_cart", items=self.cart_text(), total=self.s.order.total))
            return self.say(self.last_reply)

        # ---- pending question
        if self.pending:
            out = self._resolve_pending(text, it, mentions)
            if out is not None:
                return self.say(prefix + out)

        if "not_interested" in it and not self.s.order.lines and not mentions:
            self.s.end("NO_ORDER")
            return self.say(self.T("not_interested"))

        # ---- questions
        if ("price_q" in it or "pack_q" in it or "stock_q" in it) and not any(m.qty for m in mentions):
            ans = self._answer_question(it, mentions)
            if ans:
                return self.say(prefix + ans)

        if "suggest" in it and not any(m.qty for m in mentions):
            return self.say(prefix + self._suggest())

        # ---- order content
        if mentions:
            out = self._process_mentions(mentions, removing="remove" in it)
            if out:
                return self.say(prefix + out)

        # ---- closing signals
        if it & {"done"} or (("yes" in it or "no" in it) and self.s.order.lines):
            return self.say(prefix + self._close_or_cross_sell())
        if "no" in it and not self.s.order.lines:
            self.s.end("NO_ORDER")
            return self.say(self.T("not_interested"))

        self.fails += 1
        if self.fails >= MAX_FAILS:
            self.s.escalate("conversation_not_understood", text)
            self.s.end("ESCALATED")
            return self.say(self.T("too_many_fails"))
        return self.say(prefix + self.T("not_understood"))

    # ------------------------------------------------------------ pieces
    def _window_text(self) -> str:
        w = self.s.retailer.call_window
        return f"aapke preferred time {w} par" if self.L == "hi" else f"in your preferred window {w}"

    def _when_text(self, when: str | None) -> str:
        if not when:
            return self._window_text()
        if self.L == "hi":
            return when.replace("today after", "aaj").replace("today at", "aaj").replace(
                "tomorrow after", "kal").replace("tomorrow at", "kal") + (" ke baad" if "after" in when else " baje")
        return when

    def _pitch(self) -> str:
        recs = recommendations(self.s.retailer.retailer_id, self.d)
        self.recs = recs
        if not recs:
            return self.T("verified_generic", recs=self.T("nothing_due"))
        items = [(f"{r.label} (pichhli baar {r.last_qty})" if self.L == "hi" else f"{r.label} (last time {r.last_qty})")
                 for r in recs]
        return self.T("verified_generic", recs=self.T("recs_intro", items=join(items, self.L)))

    def _suggest(self) -> str:
        recs = recommendations(self.s.retailer.retailer_id, self.d, exclude=set(self.s.order.lines))
        if not recs:
            return self.T("nothing_due")
        self.pending = {"type": "suggest", "items": [(r.sku_id, r.suggested_qty) for r in recs]}
        return self.T("suggest", items=join([self.qty_text(r.sku_id, r.suggested_qty) for r in recs], self.L))

    def _describe(self, m: Mention) -> str:
        name = self.d.products[m.skus[0]].label if len(m.skus) == 1 else (m.text if not m.skus else
                                                                         self.d.products[m.skus[0]].name)
        return f"{name} - {m.qty}" if m.qty is not None else name

    def _line_label(self, skus: list[str]) -> str:
        return self.d.products[skus[0]].name

    def _answer_question(self, it: set[str], mentions: list[Mention]) -> str | None:
        m = mentions[0] if mentions else None
        if m and m.line_skus:
            self.context_line = m.line_skus
        if "pack_q" in it and m and m.line_skus:
            packs = join([f"{self.d.products[s].pack} (Rs {self.d.products[s].price})" for s in m.line_skus], self.L)
            return self.T("packs", line=self._line_label(m.line_skus), packs=packs) + " " + self.T("anything_else")
        if m and len(m.skus) == 1:
            p = self.d.products[m.skus[0]]
            avail = self.d.available(self.s.retailer.distributor_id, p.sku_id)
            self.focus_sku = p.sku_id
            stock = self.T("in_stock") if avail > 0 else self.T("no_stock")
            self.pending = {"type": "ask_qty", "sku": p.sku_id} if avail > 0 else None
            tail = (" " + self.T("ask_qty", item=p.label, last="")) if avail > 0 else ""
            return self.T("price", item=p.label, mrp=p.mrp, price=p.price, stock=stock) + tail
        if m and len(m.skus) > 1:
            info = "; ".join(f"{self.d.products[s].pack} - Rs {self.d.products[s].price}"
                             + ("" if self.d.available(self.s.retailer.distributor_id, s) > 0 else
                                (" (out of stock)" if self.L == "en" else " (stock nahi)")) for s in m.skus)
            return self.T("packs", line=self._line_label(m.skus), packs=info) + " " + self.T("anything_else")
        return None

    # ------------------------------------------------------------ order mentions
    def _process_mentions(self, mentions: list[Mention], removing: bool = False) -> str | None:
        """Apply every fragment that is unambiguous; ask at most ONE question per turn and
        queue the other fragments that need clarification."""
        confirmations: list[str] = []
        question: str | None = None
        first_pending = None
        for m in mentions:
            out = self._apply_mention(m, removing)
            if out is None:
                continue
            kind, text = out
            if kind == "ok":
                if text:
                    confirmations.append(text)
            elif question is None:
                question, first_pending = text, self.pending
                if self.pending is not None:
                    self.pending["ask"] = text
            else:
                self.pending = first_pending
                self.queue.append(m)
        reply = ""
        if confirmations:
            reply = self.T("added", items=join(confirmations, self.L))
        if question:
            return (reply + " " + question).strip()
        if confirmations or removing:
            return (reply + " " + self._next_step()).strip()
        return reply or None

    def _apply_mention(self, m: Mention, removing: bool) -> tuple[str, str] | None:
        hist = self.d.retailer_history(self.s.retailer.retailer_id)
        if m.line_skus and m.own_line:
            self.context_line = m.line_skus
        skus = m.skus
        if not m.own_line and m.pack and len(skus) != 1:
            # "200 ml 12 kar do" - pack without product: match against cart first, then purchase history
            for pool in (list(self.s.order.lines), list(hist)):
                hit = [x for x in pool if self._pack_ok(m.pack, x)]
                if len(hit) == 1:
                    skus = hit
                    m.line_skus = hit
                    break
        # quantity without product -> focus item ("nahi, 15 kar do")
        if not m.line_skus and not m.pack and m.qty is not None:
            if self.focus_sku:
                skus = [self.focus_sku]
            elif len(self.s.order.lines) == 1:
                skus = list(self.s.order.lines)
            else:
                return None
        if m.same_as_last and not m.line_skus and not skus:
            recs = getattr(self, "recs", None) or recommendations(self.s.retailer.retailer_id, self.d)
            added = []
            for r in recs:
                res = self.s.set_item(r.sku_id, min(r.last_qty, r.available))
                if res.ok:
                    added.append(self.qty_text(r.sku_id, min(r.last_qty, r.available)))
            return ("ok", join(added, self.L)) if added else None
        if not skus:
            if m.line_skus and m.pack:
                opts = join([self.d.products[s].pack for s in m.line_skus], self.L)
                self.pending = {"type": "clarify_pack", "skus": m.line_skus, "qty": m.qty}
                return ("q", self.T("ask_pack", line=self._line_label(m.line_skus), options=opts, usual=""))
            return None
        if len(skus) > 1 and len([x for x in skus if x in self.s.order.lines]) == 1 and not m.pack:
            skus = [x for x in skus if x in self.s.order.lines]   # correction of an item already in the order
        if len(skus) > 1:
            # brand-level mention: generic brand -> ask product line; product line -> ask pack
            in_hist = [s for s in skus if s in hist]
            if m.qty is None and not m.size_word and not m.vague_qty and in_hist and not removing:
                items = join([f"{self.d.products[s].pack if len({self.d.products[x].name for x in in_hist}) == 1 else self.d.products[s].label} "
                              f"{'ke' if self.L == 'hi' else 'x'} {hist[s].last_qty}" for s in in_hist], self.L)
                self.pending = {"type": "clarify_pack", "skus": skus, "qty": None}
                return ("q", self.T("history_brand", items=items))
            names = {self.d.products[s].name for s in skus}
            if len(names) > 2:
                opts = join(sorted(names), self.L)
                self.pending = {"type": "clarify_pack", "skus": skus, "qty": m.qty}
                return ("q", self.T("ask_line", brand=self.d.products[skus[0]].brand, options=opts))
            opts = join([self.d.products[s].pack if len(names) == 1 else self.d.products[s].label for s in skus],
                        self.L)
            usual = ""
            if in_hist:
                best = max(in_hist, key=lambda s: hist[s].avg_monthly)
                usual = self.T("usual", pack=self.d.products[best].pack)
            self.pending = {"type": "clarify_pack", "skus": skus, "qty": m.qty, "bulk": m.bulk_unit}
            return ("q", self.T("ask_pack", line=self._line_label(skus), options=opts, usual=usual))

        sku = skus[0]
        p = self.d.products[sku]
        self.focus_sku = sku
        if removing:
            res = self.s.remove_item(sku)
            return ("ok", self.T("removed", item=p.label)) if res.ok else None
        if m.bulk_unit:
            self.pending = {"type": "bulk", "sku": sku, "n": m.qty}
            self.s.event(f"UNIT CLARIFICATION: '{m.qty} {m.bulk_unit}' of {sku} - no pack conversion in master data")
            return ("q", self.T("bulk_unit", item=p.label, n=m.qty or "", unit=m.bulk_unit))
        qty = m.qty
        if m.same_as_last:
            qty = hist[sku].last_qty if sku in hist else None
        if m.vague_qty:
            last = hist[sku].last_qty if sku in hist else None
            sugg, _ = suggested_quantity(self.d, self.s.retailer, sku) if sku in hist else (None, "")
            self.pending = {"type": "ask_qty", "sku": sku}
            self.s.event(f"VAGUE QUANTITY for {sku} - asked to clarify")
            if last:
                return ("q", self.T("vague_qty", item=p.label, last=last, suggest=max(sugg or last, last + 1)))
            return ("q", self.T("ask_qty", item=p.label, last=""))
        if qty is None:
            avail = self.d.available(self.s.retailer.distributor_id, sku)
            if avail <= 0:
                return ("q", self._oos(sku))
            self.pending = {"type": "ask_qty", "sku": sku}
            last = self.T("last_was", n=hist[sku].last_qty) if sku in hist else ""
            return ("q", self.T("ask_qty", item=p.label, last=last))
        if m.relative and sku in self.s.order.lines:
            qty = self.s.order.lines[sku].qty + m.relative
        return self._set(sku, qty)

    def _set(self, sku: str, qty: int) -> tuple[str, str]:
        before = self.s.order.lines.get(sku)
        res = self.s.set_item(sku, qty)
        p = self.d.products[sku]
        if res.ok:
            if before and before.qty != qty:
                return ("ok", self.T("updated", item=p.label, qty=qty).rstrip("."))
            return ("ok", self.qty_text(sku, qty))
        if res.code == "OUT_OF_STOCK":
            return ("q", self._oos(sku, qty))
        if res.code == "EXCEEDS_STOCK":
            self.pending = {"type": "cap", "sku": sku, "avail": res.available}
            self.s.insight(f"demand {qty} > stock {res.available} for {sku} at {self.s.retailer.distributor_id}",
                           "stock_shortfall")
            return ("q", self.T("exceeds", item=p.label, avail=res.available))
        return ("q", self.T("not_understood"))

    def _oos(self, sku: str, qty: int | None = None) -> str:
        p = self.d.products[sku]
        alt = self.s.order.alternative(sku)
        self.s.insight(f"lost demand: {p.label} out of stock at {self.s.retailer.distributor_id}", "stockout")
        msg = self.T("out_of_stock", item=p.label)
        if alt:
            self.pending = {"type": "alt", "sku": alt, "qty": qty}
            msg += self.T("offer_alt", alt=self.d.products[alt].label)
        else:
            msg += " " + self.T("anything_else")
        return msg

    def _next_step(self) -> str:
        if self.queue:
            q, self.queue = self.queue, []
            out = self._process_mentions(q)
            if out:
                return out
        while self.deferred:
            p = self.deferred.pop(0)
            if p["type"] in ("cap", "alt", "ask_qty", "clarify_pack", "bulk") and p.get("ask"):
                self.pending = p
                return p["ask"]
        if not self.cross_sell_done and self.s.order.lines:
            return self._offer_cross_sell() or self.T("anything_else")
        return self.T("anything_else")

    def _offer_cross_sell(self) -> str | None:
        self.cross_sell_done = True
        if self.s.record.complaints:
            return None  # don't upsell an unhappy customer
        cs = cross_sell(self.s.retailer.retailer_id, set(self.s.order.lines), self.d)
        if not cs:
            return None
        self.pending = {"type": "cross", "sku": cs.sku_id, "qty": cs.qty}
        self.s.event(f"CROSS-SELL offered ({cs.source}): {cs.sku_id} x{cs.qty}")
        return self.T("cross_sell", pitch=cs.pitch_hi if self.L == "hi" else cs.pitch_en)

    def _close_or_cross_sell(self) -> str:
        if not self.s.order.lines:
            self.s.end("NO_ORDER")
            return self.T("not_interested")
        if not self.cross_sell_done:
            out = self._offer_cross_sell()
            if out:
                return out
        return self._read_back()

    def _read_back(self, fixed: bool = False) -> str:
        self.s.read_back()
        self.pending = {"type": "readback"}
        key = "readback_fix" if fixed else "readback"
        return self.T(key, items=self.cart_text(), total=f"{self.s.order.total:,}")

    # ------------------------------------------------------------ pending answers
    def _resolve_pending(self, text: str, it: set[str], mentions: list[Mention]) -> str | None:
        p = self.pending
        typ = p["type"]
        yes, no = "yes" in it, "no" in it or "not_interested" in it
        qty_only = [m for m in mentions if m.qty is not None and not m.line_skus and not m.pack]
        new_products = [m for m in mentions if m.line_skus and not (set(m.line_skus) & set(
            p.get("skus") or [p.get("sku")]))]
        if typ in ("cap", "alt", "ask_qty", "clarify_pack", "bulk") and new_products and not qty_only \
                and not (typ == "clarify_pack" and any(set(m.skus) & set(p["skus"]) for m in mentions)):
            # retailer moved on to another product - park this question and re-ask it afterwards
            self.deferred.append(p)
            self.pending = None
            return None

        if typ == "readback":
            if mentions and not (yes and not any(m.qty or m.line_skus for m in mentions)):
                self.pending = None
                out = self._process_mentions(mentions, removing="remove" in it)
                if self.pending:  # needs clarification first
                    return out
                return self._read_back(fixed=True)
            if yes and not no:
                res = self.s.confirm()
                if res.ok:
                    self.pending = None
                    o = self.s.record.order
                    self.s.end("ORDER_PLACED")
                    return self.T("confirmed", oid=o["order_id"], dist=self.s.retailer.distributor_id)
                return self.T("not_understood")
            if no:
                self.pending = None
                return self.T("what_change")
            return None

        if typ == "clarify_pack":
            for m in mentions:
                cands = [s for s in p["skus"] if s in (m.skus or [])] if m.line_skus else \
                    [s for s in p["skus"] if m.pack and self._pack_ok(m.pack, s)]
                if not cands and m.pack and m.line_skus:
                    continue
                if len(cands) == 1:
                    self.pending = None
                    qty = m.qty if m.qty is not None else p.get("qty")
                    rest = [x for x in mentions if x is not m]
                    m2 = Mention(text=m.text, line_skus=p["skus"], skus=cands, pack=m.pack, qty=qty,
                                 bulk_unit=m.bulk_unit or p.get("bulk"), vague_qty=m.vague_qty,
                                 same_as_last=m.same_as_last)
                    return self._process_mentions([m2] + rest)
            if mentions and any(m.skus or m.line_skus for m in mentions):
                self.pending = None
                return None  # new product mentioned - handle normally
            if no:
                self.pending = None
                return self.T("anything_else")
            return None

        if typ == "ask_qty":
            m = qty_only[0] if qty_only else next((x for x in mentions if x.skus == [p["sku"]]), None)
            if m and (m.qty is not None or m.same_as_last or m.bulk_unit or m.vague_qty):
                self.pending = None
                m2 = Mention(text=m.text, line_skus=[p["sku"]], skus=[p["sku"]], qty=m.qty, bulk_unit=m.bulk_unit,
                             vague_qty=m.vague_qty, same_as_last=m.same_as_last)
                return self._process_mentions([m2] + [x for x in mentions if x is not m])
            if no and not mentions:
                self.pending = None
                return self.T("anything_else")
            if mentions:
                self.pending = None
            return None

        if typ == "bulk":
            m = next((x for x in mentions if x.qty is not None and not x.bulk_unit), None)
            if m:
                self.pending = None
                self.s.event(f"UNIT CLARIFIED: {m.qty} pieces of {p['sku']}")
                return self._process_mentions([Mention(text=m.text, line_skus=[p["sku"]], skus=[p["sku"]],
                                                       qty=m.qty)])
            if yes and p.get("n") and ("piece" in normalise(text) or "pieces" in normalise(text)):
                self.pending = None
                return self._process_mentions([Mention(text=text, line_skus=[p["sku"]], skus=[p["sku"]],
                                                       qty=p["n"])])
            return self.T("bulk_unit", item=self.d.products[p["sku"]].label, n=p.get("n") or "",
                          unit="box" if self.L == "en" else "box") if not mentions else None

        if typ == "cap":
            m = qty_only[0] if qty_only else None
            if m:
                self.pending = None
                return self._process_mentions([Mention(text=m.text, line_skus=[p["sku"]], skus=[p["sku"]],
                                                       qty=m.qty)])
            if yes:
                self.pending = None
                return self._process_mentions([Mention(text=text, line_skus=[p["sku"]], skus=[p["sku"]],
                                                       qty=p["avail"])])
            if no:
                self.pending = None
                self.s.callback(None, f"follow up when {p['sku']} is restocked")
                return self.T("cs_declined") + " " + self._next_step()
            return None

        if typ == "alt":
            if yes and not mentions:
                self.pending = None
                if p.get("qty"):
                    return self._process_mentions([Mention(text=text, line_skus=[p["sku"]], skus=[p["sku"]],
                                                           qty=p["qty"])])
                self.pending = {"type": "ask_qty", "sku": p["sku"]}
                return self.T("ask_qty", item=self.d.products[p["sku"]].label, last="")
            if qty_only and yes:
                self.pending = None
                return self._process_mentions([Mention(text=text, line_skus=[p["sku"]], skus=[p["sku"]],
                                                       qty=qty_only[0].qty)])
            if no:
                self.pending = None
                return self.T("cs_declined") + " " + (self.T("anything_else") if not self.s.order.lines
                                                      else self._next_step())
            self.pending = None
            return None

        if typ == "cross" and re.search(r"\b(confirm|place|order kar)", normalise(text)) and not mentions:
            self.pending = None
            self.s.event(f"CROSS-SELL declined: {p['sku']}")
            return self._read_back()

        if typ == "cross":
            if qty_only and not no:
                self.pending = None
                return self._process_mentions([Mention(text=text, line_skus=[p["sku"]], skus=[p["sku"]],
                                                       qty=qty_only[0].qty)])
            if yes and not no and not any(m.line_skus for m in mentions):
                self.pending = None
                return self._process_mentions([Mention(text=text, line_skus=[p["sku"]], skus=[p["sku"]],
                                                       qty=p["qty"])])
            if no:
                self.pending = None
                self.s.event(f"CROSS-SELL declined: {p['sku']}")
                if "done" in it or not mentions:
                    return self.T("cs_declined") + " " + self.T("anything_else")
                return None
            self.pending = None
            return None

        if typ == "suggest":
            if yes and not no:
                self.pending = None
                added = []
                for sku, q in p["items"]:
                    if self.s.set_item(sku, q).ok:
                        added.append(self.qty_text(sku, q))
                return self.T("added", items=join(added, self.L)) + " " + self._next_step()
            self.pending = None
            if no and not mentions:
                return self.T("anything_else")
            return None

        if typ == "insight_callback":
            self.pending = None
            if mentions and any(m.qty for m in mentions):
                return None
            if yes:
                self.s.callback(f"next cycle (~{self.s.retailer.frequency_days} days)", "stocked up / competitor promo")
                self.s.end("NO_ORDER")
                return self.T("insight_close")
            self.s.end("NO_ORDER")
            return self.T("not_interested")

        if typ == "discount_escalate":
            self.pending = None
            if yes and not no and not mentions:
                self.s.escalate("discount_or_scheme_request", text)
                return self.T("discount_escalated")
            if no and not mentions:
                return self.T("anything_else") if self.s.order.lines else self._pitch()
            return None

        if typ == "complaint_continue":
            self.pending = None
            if mentions:
                return None
            if yes:
                return self._pitch().split("! ", 1)[-1]
            if no or "not_interested" in it:
                self.s.end("ESCALATED")
                return self.T("goodbye")
            return None

        self.pending = None
        return None

    def _pack_ok(self, pack: str, sku: str) -> bool:
        from .nlu import _pack_matches
        return _pack_matches(pack, self.d.products[sku].pack)
