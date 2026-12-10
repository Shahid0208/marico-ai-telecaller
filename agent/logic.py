"""Business logic: when to call, what to recommend, how much, when to cross-sell.

All functions are deterministic and explainable - each recommendation carries a
plain-language `reason` that the agent can say out loud and that a sales
manager can audit. The LLM never invents these numbers; it only phrases them.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .data import Data, Retailer, get_data

DUE_THRESHOLD = 0.8          # call when >=80% of the retailer's usual cycle has passed
MAX_TREND_MULTIPLIER = 1.5   # never suggest more than 1.5x the larger of the last two orders
TOP_N_RECOMMENDATIONS = 3    # a phone call can carry ~3 product suggestions before fatigue


@dataclass
class Recommendation:
    sku_id: str
    label: str
    suggested_qty: int
    last_qty: int
    prev_qty: int
    days_since: int
    due_ratio: float
    available: int
    reason: str


def _round_qty(x: float, moq: int) -> int:
    return max(moq, int(math.floor(x + 0.5)))


def suggested_quantity(data: Data, retailer: Retailer, sku_id: str) -> tuple[int, str]:
    """How much to recommend for one SKU the retailer already buys.

    need      = average monthly offtake scaled to the retailer's ordering cycle
    backlog   = extra offtake if the retailer is overdue (shelf probably empty)
    suggested = blend of what the retailer is used to ordering (last order)
                and the computed need, capped by trend and by distributor stock.
    """
    h = data.retailer_history(retailer.retailer_id)[sku_id]
    p = data.products[sku_id]
    cycle = max(retailer.frequency_days, 7)
    need = h.avg_monthly * cycle / 30
    backlog = h.avg_monthly * max(0, h.days_since - cycle) / 30
    qty = _round_qty(0.5 * h.last_qty + 0.5 * (need + backlog), p.moq)
    cap = math.ceil(MAX_TREND_MULTIPLIER * max(h.last_qty, h.prev_qty))
    qty = min(qty, cap)
    avail = data.available(retailer.distributor_id, sku_id)
    reason = (f"last order {h.last_qty}, before that {h.prev_qty}, ~{h.avg_monthly}/month, "
              f"{h.days_since} days since last order vs {cycle}-day cycle")
    if qty > avail:
        qty = avail
        reason += f"; capped to distributor stock {avail}"
    return qty, reason


def recommendations(retailer_id: str, data: Data | None = None, exclude: set[str] | None = None,
                    top_n: int = TOP_N_RECOMMENDATIONS) -> list[Recommendation]:
    """What to recommend: SKUs the retailer already buys that are due for replenishment
    and in stock, ranked by (due-ness x value), with preferred brands breaking ties."""
    data = data or get_data()
    r = data.retailers[retailer_id]
    exclude = exclude or set()
    out: list[Recommendation] = []
    for sku_id, h in data.retailer_history(retailer_id).items():
        if sku_id in exclude:
            continue
        p = data.products[sku_id]
        avail = data.available(r.distributor_id, sku_id)
        if avail <= 0:
            continue  # never recommend what the distributor cannot ship
        due = h.days_since / max(r.frequency_days, 7)
        if due < DUE_THRESHOLD:
            continue
        qty, reason = suggested_quantity(data, r, sku_id)
        if qty <= 0:
            continue
        out.append(Recommendation(sku_id, p.label, qty, h.last_qty, h.prev_qty, h.days_since, round(due, 2),
                                  avail, reason))
    pref = {b.lower() for b in r.preferred_brands}

    def score(rec: Recommendation) -> float:
        p = data.products[rec.sku_id]
        return min(rec.due_ratio, 2.5) * rec.suggested_qty * p.price * (1.15 if p.brand.lower() in pref else 1.0)

    out.sort(key=score, reverse=True)
    return out[:top_n]


# ---------------------------------------------------------------- cross-sell
_OPPORTUNITY_SKUS = {
    "saffola gold replenishment": ["P006", "P007"],
    "parachute 200 ml to 500 ml trade-up": ["P001"],
    "livon / set wet personal care cross-sell": ["P012", "P014", "P013", "P015"],
    "saffola oats cross-sell": ["P009", "P010", "P011"],
}


def peer_penetration(data: Data, outlet_type: str) -> dict[str, float]:
    """Share of similar outlets (same outlet type) that stock each SKU."""
    peers = [r for r in data.retailers.values() if r.outlet_type == outlet_type]
    counts: dict[str, int] = {}
    for r in peers:
        for sku in data.retailer_history(r.retailer_id):
            counts[sku] = counts.get(sku, 0) + 1
    return {sku: c / max(len(peers), 1) for sku, c in counts.items()}


@dataclass
class CrossSell:
    sku_id: str
    label: str
    qty: int
    pitch_en: str
    pitch_hi: str
    source: str  # "planned" (Retailer_Preferences) or "peer"


def cross_sell(retailer_id: str, cart_skus: set[str], data: Data | None = None) -> CrossSell | None:
    """One relevant, in-stock suggestion that is not already in the cart.

    Priority: the planned opportunity in Retailer_Preferences, else the SKU most
    stocked by similar outlets that this retailer has never bought (assortment
    expansion)."""
    data = data or get_data()
    r = data.retailers[retailer_id]
    hist = data.retailer_history(retailer_id)
    candidates = _OPPORTUNITY_SKUS.get((r.cross_sell or "").strip().lower(), [])
    for sku in candidates:
        if sku in cart_skus or data.available(r.distributor_id, sku) <= 0:
            continue
        p = data.products[sku]
        if sku == "P001" and "P002" not in hist:
            continue  # trade-up only makes sense for 200 ml buyers
        if sku in hist:
            qty, _ = suggested_quantity(data, r, sku)
            qty = qty or hist[sku].last_qty
            pitch_en = f"you regularly take {p.label} - last time {hist[sku].last_qty}. Shall I add {qty}?"
            pitch_hi = f"aapke store mein {p.label} regularly jaata hai - pichhli baar {hist[sku].last_qty} liye the. Kya {qty} add kar doon?"
        else:
            qty = max(p.moq, 3)
            if sku == "P001":
                small = data.products["P002"]
                per_ml_small = small.price / 200
                per_ml_big = p.price / 500
                pitch_en = (f"Parachute 500 ml works out to Rs {per_ml_big:.2f} per ml versus Rs {per_ml_small:.2f} "
                            f"for 200 ml - better margin for you. Want to try {qty} pieces?")
                pitch_hi = (f"Parachute 500 ml aapko Rs {per_ml_big:.2f} per ml padta hai, 200 ml Rs {per_ml_small:.2f} - "
                            f"margin behtar hai. {qty} pieces try karenge?")
            else:
                pitch_en = f"similar stores near you are selling {p.label} well. Want to try {qty} as a starter?"
                pitch_hi = f"aapke jaise stores mein {p.label} achha chal raha hai. Shuruaat ke liye {qty} rakh kar dekhein?"
        qty = min(qty, data.available(r.distributor_id, sku))
        return CrossSell(sku, p.label, qty, pitch_en, pitch_hi, "planned")

    pen = peer_penetration(data, r.outlet_type)
    options = [(v, s) for s, v in pen.items() if s not in hist and s not in cart_skus
               and data.available(r.distributor_id, s) > 0]
    if not options:
        return None
    _, sku = max(options)
    p = data.products[sku]
    qty = min(max(p.moq, 3), data.available(r.distributor_id, sku))
    share = int(round(pen[sku] * 100))
    return CrossSell(sku, p.label, qty,
                     f"{share}% of {r.outlet_type.lower()} outlets like yours stock {p.label}. Want to try {qty} as a starter?",
                     f"aapke area ke jaise {share}% {r.outlet_type} outlets {p.label} rakhte hain. Shuruaat ke liye {qty} rakh kar dekhein?",
                     "peer")


# ---------------------------------------------------------------- call plan
@dataclass
class CallPlanRow:
    retailer_id: str
    name: str
    city: str
    language: str
    distributor_id: str
    call_window: str
    days_since_last_order: int
    frequency_days: int
    due_ratio: float
    due_skus: int
    expected_order_value: int
    cross_sell: str
    priority: float
    decision: str


def call_plan(data: Data | None = None) -> list[CallPlanRow]:
    """When to call: retailers whose ordering cycle is (nearly) due, ranked by
    expected value; do-not-call retailers are excluded outright."""
    data = data or get_data()
    max_tov = max(r.typical_order_value for r in data.retailers.values()) or 1
    rows: list[CallPlanRow] = []
    for r in data.retailers.values():
        hist = data.retailer_history(r.retailer_id)
        days = min((h.days_since for h in hist.values()), default=999)
        due_ratio = days / max(r.frequency_days, 7)
        recs = recommendations(r.retailer_id, data, top_n=99)
        # expected value = what the call will actually pitch (top recommendations), not the whole basket
        exp_value = sum(rec.suggested_qty * data.products[rec.sku_id].price for rec in recs[:TOP_N_RECOMMENDATIONS])
        stock_ok = 1.0 if recs else 0.0
        priority = (40 * min(due_ratio, 2) / 2 + 30 * r.typical_order_value / max_tov
                    + 15 * (r.cross_sell.lower() != "no clear opportunity") + 15 * stock_ok)
        if r.do_not_call:
            decision, priority = "EXCLUDE - do-not-call", 0.0
        elif due_ratio >= DUE_THRESHOLD and recs:
            decision = "CALL TODAY"
        elif recs:
            decision = "CALL - SKU-level replenishment due"
        else:
            decision = "SKIP - nothing due / in stock"
        rows.append(CallPlanRow(r.retailer_id, r.name, r.city, r.language, r.distributor_id, r.call_window, days,
                                r.frequency_days, round(due_ratio, 2), len(recs), int(exp_value), r.cross_sell,
                                round(priority, 1), decision))
    rows.sort(key=lambda x: x.priority, reverse=True)
    return rows
