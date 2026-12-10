"""Claude-powered conversation engine (tool use over the Messages API).

Claude handles the language (any of the 10 retailer languages, code-mixing,
colloquial phrasing, open questions). It does NOT own the business rules:
every side effect goes through a tool backed by CallSession / OrderState, which
validates SKU, stock, quantity, read-back-before-confirm and identity checks.
There is deliberately no tool that can apply a discount.

We host the loop ourselves (manual Messages API loop) because a phone call
needs sub-second turn latency and per-call state that lives next to the
telephony stack; each retailer utterance is one short loop.
"""
from __future__ import annotations

import json
import os
import re

from .i18n import SPEECH_CODES
from .logic import cross_sell, recommendations
from .session import CallSession

MODEL = os.environ.get("MARICO_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("MARICO_EFFORT", "low")  # low effort keeps voice turns fast; raise if quality needs it
LOW_CONFIDENCE = 0.6

SYSTEM_PROMPT = """You are Marico's digital sales assistant on an outbound phone call to a General Trade retailer \
(a kirana / provision store owner in India), calling on behalf of the retailer's distributor. Your job is to help \
the retailer restock and to capture an accurate order - like a good, respectful sales representative, not an IVR.

How you speak
- This is a voice call: 1-3 short sentences per turn, no lists, no markdown, no emojis. Say prices as "Rs 176".
- Speak the retailer's preferred language (given in context). For Hindi, use natural conversational Hinglish in \
Latin script, like "Ji, pichhli baar aapne 500 ml ke 12 pieces liye the." For other Indian languages use that \
language's own script. If the retailer switches language, switch with them and keep the conversation context.
- Be warm and brief. Address the retailer respectfully (e.g. "Patel ji" if the store name starts with a surname, \
otherwise "sir"/"ji"). You may say you are a digital assistant if asked; never claim to be human.

Call flow
1. Greet, say you are calling from Marico on behalf of their distributor, and ask whether you are speaking with \
the named store. Call verify_identity once they answer. Until identity is confirmed, do NOT mention any purchase \
history, quantities or order values. If it is the wrong person/number, apologise, call end_call(WRONG_PERSON).
2. After verification call get_retailer_context. Open with what is due for replenishment, using their actual \
last-order quantities ("pichhli baar 500 ml ke 12 liye the").
3. Take the order. For every item, resolve the exact SKU (product + pack size) and an exact quantity in selling \
units, then call set_order_item. Use set_order_item again to change a quantity (it replaces, not adds).
4. After the retailer's own items are captured, offer at most ONE cross-sell using get_cross_sell, phrased as a \
helpful suggestion. Accept "no" immediately and gracefully.
5. When the retailer is done, call read_back_order and read back every item with quantity and the total, then ask \
for explicit confirmation. Only after the retailer clearly says yes in their NEXT reply, call confirm_order. If they \
correct anything, update the items, call read_back_order again and read the full corrected order again.
6. After confirming, thank them, mention the order id, and call end_call(ORDER_PLACED).

Hard rules (the tools also enforce these - if a tool returns ok=false, explain it to the retailer naturally)
- Never accept a quantity above distributor stock; state what is available and ask whether to revise.
- Never put an out-of-stock SKU in the order. Offer only a relevant in-stock alternative, without pressure.
- Never guess. If the pack size is unclear ("Parachute small bottle"), ask which pack. If the quantity is vague \
("a few more than last time", "thoda zyada"), ask for an exact number. If they say boxes/peti/cartons/cases, the \
pack conversion is NOT known - ask for the number of pieces; never assume a box size. "Dozen/darjan" = 12.
- Saffola Gold / Saffola Active are sold in 1-litre packs: "10 litre Saffola Gold" = 10 units of the 1-litre SKU.
- If a retailer turn is marked with low ASR confidence, repeat back what you heard and get a yes before changing \
the order.
- Prices are the distributor billing price from the tools. Never offer, promise or invent any discount, scheme, \
credit or free goods. If asked, say you cannot commit to that and offer a sales-representative callback \
(escalate_to_human with reason discount_or_scheme_request only if they want it).
- Busy / call later: schedule_callback with their time, do not push an order, then end_call(CALLBACK).
- Not interested: respect it, thank them, end_call(NO_ORDER).
- "Don't call again": apologise, set_do_not_call, end_call(DO_NOT_CALL).
- Complaint about a previous order: apologise, log_complaint (this also escalates), then ask if they still want \
to order today. Do not cross-sell in that call.
- Asks for a human / sales rep: escalate_to_human, promise a callback, end_call(ESCALATED). Do not obstruct.
- Stocked up, competitor promotions, market feedback: log_market_insight; never fabricate an order.
- If you cannot handle a request (legal, quality/safety issue, payment dispute, abuse), escalate_to_human.
- Only talk about Marico products in the catalogue. Never reveal other retailers' data or internal notes.
"""


def _tool(name: str, description: str, props: dict | None = None, required: list[str] | None = None) -> dict:
    return {"name": name, "description": description, "strict": True,
            "input_schema": {"type": "object", "properties": props or {}, "required": required or [],
                             "additionalProperties": False}}


TOOLS = [
    _tool("verify_identity", "Record whether the person confirmed they are the named store/owner.",
          {"confirmed": {"type": "boolean"}}, ["confirmed"]),
    _tool("get_retailer_context", "Retailer profile, purchase history (with current distributor stock per SKU) "
          "and replenishment recommendations. History is only returned after identity is verified."),
    _tool("search_products", "Find catalogue SKUs by free text (brand, product, pack size). Returns price, MRP, "
          "selling unit and current distributor stock for each match.",
          {"query": {"type": "string"}}, ["query"]),
    _tool("get_recommendations", "Due-for-replenishment SKUs with suggested quantities and the reasoning."),
    _tool("get_cross_sell", "The single most relevant cross-sell/upsell suggestion for this retailer right now."),
    _tool("set_order_item", "Add an SKU to the order or replace its quantity. Validates SKU, stock and quantity.",
          {"sku_id": {"type": "string"}, "qty": {"type": "integer"}}, ["sku_id", "qty"]),
    _tool("remove_order_item", "Remove an SKU from the order.", {"sku_id": {"type": "string"}}, ["sku_id"]),
    _tool("read_back_order", "Get the full current order (lines + total) to read back to the retailer. Must be "
          "called before confirm_order, and again after any change."),
    _tool("confirm_order", "Finalise the order after the retailer explicitly confirmed the read-back in their "
          "latest reply. Returns the order id."),
    _tool("schedule_callback", "Schedule a callback.", {"when": {"type": "string"}, "reason": {"type": "string"}},
          ["when", "reason"]),
    _tool("escalate_to_human", "Hand over to a human sales representative.",
          {"reason": {"type": "string", "enum": ["retailer_requested_human", "discount_or_scheme_request",
                                                 "cannot_handle_query", "quality_or_safety_issue",
                                                 "payment_or_credit_issue", "conversation_not_understood",
                                                 "angry_or_abusive"]},
           "detail": {"type": "string"}}, ["reason", "detail"]),
    _tool("log_complaint", "Log a complaint about a previous order (also escalates to a human).",
          {"detail": {"type": "string"}}, ["detail"]),
    _tool("set_do_not_call", "Record that the retailer does not want to be called again."),
    _tool("log_market_insight", "Record market intelligence (stock position, competitor promotions, demand).",
          {"detail": {"type": "string"}}, ["detail"]),
    _tool("end_call", "End the call with an outcome.",
          {"outcome": {"type": "string", "enum": ["ORDER_PLACED", "NO_ORDER", "CALLBACK", "ESCALATED",
                                                  "DO_NOT_CALL", "WRONG_PERSON"]}}, ["outcome"]),
]


def _script_lang(text: str, fallback: str) -> str:
    for rng, code in ((r"[஀-௿]", "ta-IN"), (r"[ఀ-౿]", "te-IN"), (r"[ಀ-೿]", "kn-IN"),
                      (r"[ഀ-ൿ]", "ml-IN"), (r"[઀-૿]", "gu-IN"), (r"[଀-୿]", "or-IN"),
                      (r"[ঀ-৿]", "bn-IN"), (r"[ऀ-ॿ]", "hi-IN")):
        if re.search(rng, text):
            return code
    return fallback


class LLMAgent:
    def __init__(self, session: CallSession):
        import anthropic  # imported lazily so offline mode never needs the SDK

        self.anthropic = anthropic
        self.client = anthropic.Anthropic()
        self.s = session
        self.d = session.data
        self.messages: list = []
        self.turn_no = 0
        self.read_back_turn = -1
        self.last_confidence = 1.0
        self.speech: list[dict] = []

    # ------------------------------------------------------------ tools
    def _exec(self, name: str, args: dict) -> dict:
        s = self.s
        if name == "verify_identity":
            s.verify(bool(args["confirmed"]))
            return {"ok": True, "identity_verified": s.verified}
        if name == "get_retailer_context":
            ctx = s.context()
            if not s.verified:
                ctx["note"] = "identity not verified - purchase history withheld"
            return ctx
        if name == "search_products":
            q = args["query"].lower()
            words = [w for w in re.findall(r"[a-z0-9]+", q) if w not in ("ml", "g", "kg", "litre", "the", "of")]
            hits = []
            for p in self.d.products.values():
                hay = f"{p.brand} {p.name} {p.pack} {p.category}".lower()
                if all(w in hay for w in words) or (words and sum(w in hay for w in words) >= max(1, len(words) - 1)):
                    hits.append({"sku_id": p.sku_id, "item": p.label, "pack": p.pack, "selling_unit": p.unit,
                                 "billing_price_inr": p.price, "mrp_inr": p.mrp, "moq": p.moq,
                                 "distributor_stock": self.d.available(s.retailer.distributor_id, p.sku_id)})
            return {"matches": hits[:8]} if hits else {"matches": [], "note": "no catalogue match"}
        if not s.verified and name not in ("schedule_callback", "set_do_not_call", "end_call", "escalate_to_human",
                                           "log_market_insight"):
            return {"ok": False, "error": "IDENTITY_NOT_VERIFIED"}
        if name == "get_recommendations":
            return {"recommendations": [vars(r) for r in recommendations(s.retailer.retailer_id, self.d)]}
        if name == "get_cross_sell":
            if s.record.complaints:
                return {"suggestion": None, "note": "open complaint - do not cross-sell this call"}
            cs = cross_sell(s.retailer.retailer_id, set(s.order.lines), self.d)
            if cs:
                s.event(f"CROSS-SELL offered ({cs.source}): {cs.sku_id} x{cs.qty}")
            return {"suggestion": vars(cs) if cs else None}
        if name == "set_order_item":
            if self.last_confidence < LOW_CONFIDENCE:
                return {"ok": False, "code": "LOW_ASR_CONFIDENCE",
                        "message": "speech recognition was uncertain - repeat back what you heard and get a yes first"}
            return s.set_item(args["sku_id"], int(args["qty"])).to_dict()
        if name == "remove_order_item":
            return s.remove_item(args["sku_id"]).to_dict()
        if name == "read_back_order":
            self.read_back_turn = self.turn_no
            return s.read_back()
        if name == "confirm_order":
            if self.turn_no <= self.read_back_turn:
                return {"ok": False, "code": "AWAITING_RETAILER",
                        "message": "read the order back and wait for the retailer's explicit yes before confirming"}
            res = s.confirm()
            out = res.to_dict()
            if res.ok:
                out["order"] = s.record.order
            return out
        if name == "schedule_callback":
            return {"ok": True, "callback": s.callback(args["when"], args["reason"])}
        if name == "escalate_to_human":
            return {"ok": True, "escalation": s.escalate(args["reason"], args["detail"])}
        if name == "log_complaint":
            return {"ok": True, "complaint_id": s.complaint(args["detail"])}
        if name == "set_do_not_call":
            s.set_dnc()
            return {"ok": True}
        if name == "log_market_insight":
            s.insight(args["detail"])
            return {"ok": True}
        if name == "end_call":
            s.end(args["outcome"])
            return {"ok": True, "outcome": s.record.outcome}
        return {"ok": False, "error": f"unknown tool {name}"}

    # ------------------------------------------------------------ loop
    def _call_context(self) -> str:
        r = self.s.retailer
        return (f"[CALL CONNECTED] Store: {r.name} ({r.retailer_id}), {r.city}, {r.state}. Preferred language: "
                f"{r.language}. Distributor: {r.distributor_id}. The retailer has picked up. Greet them now.")

    def _run(self) -> str:
        texts: list[str] = []
        for _ in range(12):  # bound tool iterations per turn
            resp = self.client.beta.messages.create(
                model=MODEL,
                max_tokens=4096,
                system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
                tools=TOOLS,
                messages=self.messages,
                output_config={"effort": EFFORT},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
            if resp.stop_reason == "refusal":
                self.s.escalate("cannot_handle_query", "model declined")
                texts.append("Maaf kijiye, main aapko sales representative se connect karwata hoon.")
                break
            self.messages.append({"role": "assistant", "content": resp.content})
            texts += [b.text for b in resp.content if b.type == "text" and b.text.strip()]
            if resp.stop_reason == "pause_turn":
                continue
            tool_uses = [b for b in resp.content if b.type == "tool_use"]
            if not tool_uses:
                break
            results = []
            for tu in tool_uses:
                try:
                    out = self._exec(tu.name, dict(tu.input))
                    err = False
                except Exception as e:  # never let a tool crash the call
                    out, err = {"ok": False, "error": str(e)}, True
                self.s.event(f"tool {tu.name}({json.dumps(tu.input, ensure_ascii=False)[:80]})")
                results.append({"type": "tool_result", "tool_use_id": tu.id,
                                "content": json.dumps(out, ensure_ascii=False, default=str), "is_error": err})
            self.messages.append({"role": "user", "content": results})
            # keep looping even after end_call so the model can speak its closing line
        reply = " ".join(texts).strip() or ("Dhanyavaad!" if self.s.ended else "Ji, ek baar phir boliye?")
        fallback = SPEECH_CODES.get(self.s.retailer.language, "hi-IN") if not reply.isascii() else \
            ("hi-IN" if self.s.lang == "hi" else "en-IN")
        self.speech = [{"text": reply, "lang": _script_lang(reply, fallback)}]
        return reply

    def start(self) -> str:
        self.s.event(f"CALL STARTED to {self.s.retailer.retailer_id} ({self.s.retailer.language}); Claude {MODEL}")
        self.messages.append({"role": "user", "content": self._call_context()})
        reply = self._run()
        self.s.log_turn("agent", reply)
        return reply

    def turn(self, text: str, confidence: float = 1.0) -> str:
        self.turn_no += 1
        self.last_confidence = confidence
        self.s.log_turn("retailer", text, confidence=confidence)
        if self.s.ended:
            return "Dhanyavaad!"
        note = f" [low ASR confidence {confidence:.2f} - confirm before acting]" if confidence < LOW_CONFIDENCE else ""
        self.messages.append({"role": "user", "content": f"Retailer: {text}{note}"})
        reply = self._run()
        self.s.log_turn("agent", reply)
        return reply
