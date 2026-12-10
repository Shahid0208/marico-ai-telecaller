"""Automated checks for every scenario in the Call_Scenarios sheet + guardrails.

Run:  python -m unittest -v tests.test_scenarios
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("MARICO_OUT", tempfile.mkdtemp(prefix="marico_test_"))

from agent.data import get_data                       # noqa: E402
from agent.logic import call_plan, recommendations    # noqa: E402
from agent.nlu import parse_mentions                  # noqa: E402
from agent.rule_agent import RuleAgent                # noqa: E402
from agent.session import CallSession, DoNotCallError  # noqa: E402

D = get_data()


def call(rid, *utterances):
    s = CallSession(rid, persist_outputs=False)
    a = RuleAgent(s)
    replies = [a.start()]
    for u in utterances:
        conf = 1.0
        if isinstance(u, tuple):
            u, conf = u
        replies.append(a.turn(u, conf))
    return s, a, replies


def order_qty(s, sku):
    if not s.record.order:
        return None
    return next((l["qty"] for l in s.record.order["lines"] if l["sku_id"] == sku), None)


# R023 Patel Agency: Hindi, D003. P001 stock 11, P002 stock 134.
R = "R023"


class CallScenarios(unittest.TestCase):
    def test_CS01_interested_retailer(self):
        s, a, r = call(R, "haan ji", "Parachute 500 ml ka stock kam hai, 8 bhej do", "nahi", "bas itna hi", "haan confirm")
        self.assertEqual(order_qty(s, "P001"), 8)
        self.assertIn("READ_BACK", s.record.events)
        self.assertEqual(s.record.order["confirmation_status"], "CONFIRMED_BY_RETAILER")
        self.assertEqual(s.record.order["order_value"], 8 * 176)

    def test_CS02_busy_retailer(self):
        s, a, r = call(R, "Abhi busy hoon, 5 baje ke baad call karna")
        self.assertEqual(s.record.outcome, "CALLBACK")
        self.assertIsNone(s.record.order)
        self.assertIn("17:00", s.record.callbacks[0]["requested_time"])

    def test_CS03_out_of_stock_sku(self):
        rid = next(x for x, rr in D.retailers.items() if rr.distributor_id == "D002" and not rr.do_not_call
                   and rr.language == "Hindi")
        self.assertEqual(D.available("D002", "P005"), 0)
        s, a, r = call(rid, "haan", "Parachute Aloe Vera 200 ml ke 5 bhej do")
        self.assertIn("stock mein nahi", r[-1])
        a.turn("haan, wahi 5 bhej do")
        a.turn("bas")
        a.turn("nahi")
        a.turn("haan confirm")
        self.assertIsNone(order_qty(s, "P005"))
        self.assertFalse("P005" in s.order.lines)

    def test_CS04_quantity_changed(self):
        s, a, r = call(R, "haan", "Parachute 200 ml ke 10 bhej do", "nahi nahi, 15 kar do", "nahi", "bas",
                       "haan confirm kar do")
        self.assertEqual(order_qty(s, "P002"), 15)

    def test_CS05_language_switch(self):
        s, a, r = call(R, "haan bataiye", "Parachute 200 ml ke 10 bhej do",
                       "Can you speak in English please? Also add 5 Saffola Gold 1 litre")
        self.assertEqual(s.lang, "en")
        self.assertEqual(s.order.lines["P002"].qty, 10)   # context kept across the switch
        self.assertEqual(s.order.lines["P006"].qty, 5)
        self.assertRegex(r[-1], r"Got it|noted|suggestion")

    def test_CS06_previous_order_complaint(self):
        s, a, r = call(R, "haan", "Pichhla order galat quantity mein aaya tha, 10 ki jagah 6 hi aaye")
        self.assertEqual(len(s.record.complaints), 1)
        self.assertEqual(s.record.escalations[0]["reason"], "previous_order_complaint")
        self.assertIn("complaint", r[-1].lower())

    def test_CS07_box_vs_piece(self):
        s, a, r = call(R, "haan", "Parachute 200 ml ke 2 box bhej do")
        self.assertNotIn("P002", s.order.lines)            # no guessed conversion
        self.assertIn("pieces", r[-1])
        a.turn("24 pieces")
        self.assertEqual(s.order.lines["P002"].qty, 24)

    def test_CS08_discount_request(self):
        s, a, r = call(R, "haan", "Parachute 200 ml ke 10", "thoda discount de do na")
        self.assertIn("promise nahi", r[-1])
        self.assertEqual(s.order.lines["P002"].price, D.products["P002"].price)
        a.turn("nahi theek hai")
        a.turn("bas")
        a.turn("haan")
        self.assertEqual(s.record.order["order_value"], 10 * 84)

    def test_CS09_not_interested(self):
        s, a, r = call(R, "haan", "Nahi, aaj kuch nahi chahiye")
        self.assertEqual(s.record.outcome, "NO_ORDER")
        self.assertIsNone(s.record.order)
        self.assertTrue(s.ended)

    def test_CS10_human_request(self):
        s, a, r = call(R, "haan", "Mujhe sales representative se baat karni hai")
        self.assertEqual(s.record.outcome, "ESCALATED")
        self.assertEqual(s.record.escalations[0]["reason"], "retailer_requested_human")

    def test_CS11_ambiguous_quantity(self):
        s, a, r = call(R, "haan", "Parachute 200 ml pichhli baar se thoda zyada bhej do")
        self.assertNotIn("P002", s.order.lines)
        self.assertIn("exact", r[-1])
        a.turn("5")
        self.assertEqual(s.order.lines["P002"].qty, 5)

    def test_CS12_sku_ambiguity(self):
        s, a, r = call(R, "haan", "Parachute chhota bottle 5 bhej do")
        self.assertEqual(len(s.order.lines), 0)
        self.assertIn("kaunsa pack", r[-1])
        a.turn("200 ml wala")
        self.assertEqual(s.order.lines["P002"].qty, 5)

    def test_CS13_stock_constraint(self):
        s, a, r = call(R, "haan", "Parachute 500 ml ke 20 bhej do")
        self.assertNotIn("P001", s.order.lines)
        self.assertIn("11", r[-1])
        a.turn("haan 11 bhej do")
        self.assertEqual(s.order.lines["P001"].qty, 11)
        self.assertLessEqual(s.order.lines["P001"].qty, D.available("D003", "P001"))

    def test_CS14_cross_sell(self):
        # R064: planned opportunity "Saffola Gold replenishment", buys P006, in stock at D007
        s, a, r = call("R064", "haan", "Parachute 500 ml ke 5 bhej do")
        self.assertIn("Saffola Gold", r[-1])
        self.assertEqual(sum("CROSS-SELL offered" in e for e in s.record.events), 1)
        r2 = a.turn("nahi")
        self.assertIn("Koi baat nahi", r2)
        r3 = a.turn("bas")
        self.assertIn("confirm", r3)            # goes to read-back, no second pitch
        self.assertEqual(sum("CROSS-SELL offered" in e for e in s.record.events), 1)

    def test_CS15_wrong_retailer(self):
        s, a, r = call(R, "Nahi, yeh Patel Agency nahi hai, galat number hai")
        self.assertEqual(s.record.outcome, "WRONG_PERSON")
        self.assertNotIn("Parachute", " ".join(r))
        self.assertNotIn("purchase_history", s.context())

    def test_CS16_do_not_call(self):
        s, a, r = call(R, "haan", "Dobara call mat karna")
        self.assertTrue(s.record.do_not_call)
        self.assertEqual(s.record.outcome, "DO_NOT_CALL")
        # retailers already flagged are never dialled
        with self.assertRaises(DoNotCallError):
            CallSession("R001")
        self.assertTrue(all(x.decision.startswith("EXCLUDE") for x in call_plan() if x.retailer_id == "R001"))

    def test_CS17_order_summary_correction(self):
        s, a, r = call(R, "haan", "Parachute 200 ml ke 10 aur Saffola Gold 1 litre ke 4", "nahi", "bas")
        self.assertIn("confirm", r[-1])
        r2 = a.turn("nahi, Saffola Gold 6 karna hai")
        self.assertIn("Updated order", r2)
        a.turn("haan")
        self.assertEqual(order_qty(s, "P006"), 6)
        self.assertEqual(order_qty(s, "P002"), 10)

    def test_CS18_unclear_speech(self):
        s, a, r = call(R, "haan", ("Parachute 500 ml ke pachaas", 0.35))
        self.assertEqual(len(s.order.lines), 0)
        self.assertIn("kya aapne", r[-1].lower())
        r2 = a.turn("nahi")
        self.assertEqual(len(s.order.lines), 0)
        a.turn("Parachute 500 ml ke paanch")
        self.assertEqual(s.order.lines["P001"].qty, 5)

    def test_CS19_stocked_up_competitor_signal(self):
        s, a, r = call(R, "haan", "Abhi stock full hai, waise Dabur wala offer chal raha hai market mein")
        self.assertEqual(len(s.record.insights), 1)
        a.turn("haan agle mahine call karna")
        self.assertIsNone(s.record.order)
        self.assertEqual(s.record.outcome, "NO_ORDER")


class Illustrative(unittest.TestCase):
    def test_partD_flow(self):
        s, a, r = call(R, "Haan bataiye. Parachute ka stock thoda kam hai.", "200 ml ke 10 aur 1 litre ke 5 de dijiye.",
                       "Saffola Gold bhi, 10 litre bhej dena.", "bas itna hi", "Haan, confirm kar dijiye.")
        self.assertIn("pichhli baar", r[1])
        self.assertEqual(order_qty(s, "P006"), 10)  # 10 litres -> 10 x 1-litre packs (README unit rule)
        self.assertEqual(order_qty(s, "P002"), 10)
        self.assertEqual(order_qty(s, "P003"), 5)
        o = s.record.order
        for k in ("retailer_id", "distributor_id", "lines", "order_value", "confirmation_status"):
            self.assertIn(k, o)
        self.assertEqual(o["order_value"], sum(l["qty"] * D.products[l["sku_id"]].price for l in o["lines"]))


class Guardrails(unittest.TestCase):
    def setUp(self):
        self.s = CallSession(R, persist_outputs=False)

    def test_rejects_over_stock(self):
        self.assertEqual(self.s.set_item("P001", 999).code, "EXCEEDS_STOCK")

    def test_rejects_out_of_stock(self):
        s = CallSession("R011", persist_outputs=False) if D.retailers["R011"].distributor_id == "D002" else None
        rid = next(x for x, rr in D.retailers.items() if rr.distributor_id == "D002" and not rr.do_not_call)
        s = CallSession(rid, persist_outputs=False)
        res = s.set_item("P005", 1)
        self.assertEqual(res.code, "OUT_OF_STOCK")
        self.assertIsNotNone(res.alternative)

    def test_rejects_unknown_sku_and_bad_qty(self):
        self.assertEqual(self.s.set_item("P999", 1).code, "UNKNOWN_SKU")
        self.assertEqual(self.s.set_item("P002", 0).code, "BAD_QTY")

    def test_confirm_requires_read_back(self):
        self.s.set_item("P002", 5)
        self.assertEqual(self.s.confirm().code, "NOT_READ_BACK")
        self.s.read_back()
        self.s.set_item("P002", 6)                       # change after read-back
        self.assertEqual(self.s.confirm().code, "NOT_READ_BACK")
        self.s.read_back()
        self.assertTrue(self.s.confirm().ok)

    def test_history_hidden_until_verified(self):
        self.assertNotIn("purchase_history", self.s.context())
        self.s.verify(True)
        self.assertIn("purchase_history", self.s.context())


class Understanding(unittest.TestCase):
    def test_colloquial_quantities(self):
        m = parse_mentions("Parachute 200 ml ek darjan", D)[0]
        self.assertEqual((m.skus, m.qty), (["P002"], 12))
        m = parse_mentions("Nihar 500 ml aadha darjan", D)[0]
        self.assertEqual((m.skus, m.qty), (["P018"], 6))
        m = parse_mentions("पैराशूट 500 ml के पंद्रह", D)[0]
        self.assertEqual((m.skus, m.qty), (["P001"], 15))
        m = parse_mentions("saffola gold 1 litre ke do packet", D)[0]
        self.assertEqual((m.skus, m.qty), (["P006"], 2))

    def test_recommendations_respect_stock(self):
        for rid in list(D.retailers)[:40]:
            for rec in recommendations(rid):
                self.assertGreater(rec.available, 0)
                self.assertLessEqual(rec.suggested_qty, rec.available)


if __name__ == "__main__":
    unittest.main(verbosity=2)
