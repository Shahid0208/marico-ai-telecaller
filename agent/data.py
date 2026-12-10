"""Data layer: loads the synthetic workbook once and exposes typed lookups.

In production this module is the seam where the Excel file is replaced by the
DMS / SFA / distributor-inventory APIs. Everything above it only calls these
functions, never the workbook directly.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache

from openpyxl import load_workbook

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKBOOK = os.environ.get("MARICO_DATA", os.path.join(ROOT, "Marico_Synthetic_Data.xlsx"))


@dataclass
class Product:
    sku_id: str
    brand: str
    name: str
    pack: str
    category: str
    mrp: int
    price: int  # distributor billing price - used for order value
    unit: str
    moq: int

    @property
    def label(self) -> str:
        return f"{self.name} {self.pack}"


@dataclass
class Retailer:
    retailer_id: str
    name: str
    city: str
    state: str
    language: str
    outlet_type: str
    segment: str
    distributor_id: str
    contact_id: str
    monthly_sales: int
    # preferences
    call_window: str = ""
    preferred_brands: list[str] = field(default_factory=list)
    frequency_days: int = 30
    typical_order_value: int = 0
    cross_sell: str = ""
    do_not_call: bool = False


@dataclass
class HistoryRow:
    sku_id: str
    order_date: str
    last_qty: int
    prev_qty: int
    avg_monthly: int
    days_since: int


@dataclass
class StockRow:
    distributor_id: str
    sku_id: str
    available: int
    status: str
    updated: str


def _rows(ws):
    it = ws.iter_rows(values_only=True)
    header = [str(h).strip() for h in next(it)]
    for r in it:
        if r is None or all(v is None for v in r):
            continue
        yield dict(zip(header, r))


class Data:
    def __init__(self, path: str = WORKBOOK):
        wb = load_workbook(path, read_only=True, data_only=True)
        self.products: dict[str, Product] = {}
        for r in _rows(wb["Product_Master"]):
            p = Product(r["SKU_ID"], r["Brand"], r["Product_Name"], str(r["Pack_Size"]), r["Category"],
                        int(r["MRP_INR"]), int(r["Distributor_Billing_Price_INR"]), r["Selling_Unit"],
                        int(r["MOQ_Units"] or 1))
            self.products[p.sku_id] = p

        self.retailers: dict[str, Retailer] = {}
        for r in _rows(wb["Retailer_Master"]):
            self.retailers[r["Retailer_ID"]] = Retailer(
                r["Retailer_ID"], r["Retailer_Name"], r["City"], r["State"], r["Preferred_Language"],
                r["Outlet_Type"], r["Retailer_Segment"], r["Distributor_ID"], r["Synthetic_Contact_ID"],
                int(r["Estimated_Monthly_Sales_INR"]))
        for r in _rows(wb["Retailer_Preferences"]):
            ret = self.retailers.get(r["Retailer_ID"])
            if not ret:
                continue
            ret.call_window = r["Preferred_Calling_Window"]
            # Retailer_Preferences language wins if the two sheets ever disagree (most recent source).
            ret.language = r["Preferred_Language"] or ret.language
            ret.preferred_brands = [b.strip() for b in str(r["Preferred_Brands"]).split(",") if b.strip()]
            ret.frequency_days = int(r["Purchase_Frequency_Days"])
            ret.typical_order_value = int(r["Typical_Order_Value_INR"])
            ret.cross_sell = r["Cross_Sell_Opportunity"]
            ret.do_not_call = str(r["Do_Not_Call_Flag"]).strip().lower() == "yes"

        self.history: dict[str, dict[str, HistoryRow]] = {}
        for r in _rows(wb["Purchase_History"]):
            h = HistoryRow(r["SKU_ID"], str(r["Order_Date"])[:10], int(r["Last_Order_Quantity_Units"]),
                           int(r["Previous_Order_Quantity_Units"]), int(r["Average_Monthly_Quantity_Units"]),
                           int(r["Days_Since_Last_Order"]))
            self.history.setdefault(r["Retailer_ID"], {})[h.sku_id] = h

        self.stock: dict[tuple[str, str], StockRow] = {}
        for r in _rows(wb["Distributor_Inventory"]):
            s = StockRow(r["Distributor_ID"], r["SKU_ID"], int(r["Available_Stock_Units"]), r["Stock_Status"],
                         str(r["Last_Updated"])[:10])
            self.stock[(s.distributor_id, s.sku_id)] = s

        self.scenarios = list(_rows(wb["Call_Scenarios"]))
        wb.close()

    # ---- lookups -------------------------------------------------------
    def available(self, distributor_id: str, sku_id: str) -> int:
        s = self.stock.get((distributor_id, sku_id))
        return s.available if s else 0

    def reserve(self, distributor_id: str, sku_id: str, qty: int) -> None:
        """Decrement the in-memory snapshot when an order is confirmed, so later calls in the same
        run cannot sell the same units twice (production: a reservation API on the DMS)."""
        s = self.stock.get((distributor_id, sku_id))
        if s:
            s.available = max(0, s.available - qty)
            if s.available == 0:
                s.status = "Out of stock"

    def stock_row(self, distributor_id: str, sku_id: str) -> StockRow | None:
        return self.stock.get((distributor_id, sku_id))

    def retailer_history(self, retailer_id: str) -> dict[str, HistoryRow]:
        return self.history.get(retailer_id, {})


@lru_cache(maxsize=1)
def get_data() -> Data:
    return Data()
