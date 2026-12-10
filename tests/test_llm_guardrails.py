"""The Claude engine is held to the same guardrails. A scripted fake client plays
the model (including deliberately bad tool calls) so this runs without an API key."""
import os
import sys
import unittest
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import anthropic  # noqa: F401
    HAVE_SDK = True
except ImportError:
    HAVE_SDK = False


def fake_client(script, calls):
    class Msgs:
        def create(self, **kw):
            calls.append(kw)
            blocks = []
            for i, b in enumerate(script.pop(0)):
                if b[0] == "text":
                    blocks.append(NS(type="text", text=b[1]))
                else:
                    blocks.append(NS(type="tool_use", id=f"t{len(calls)}_{i}", name=b[1], input=b[2]))
            stop = "tool_use" if any(x.type == "tool_use" for x in blocks) else "end_turn"
            return NS(stop_reason=stop, content=blocks)
    return NS(beta=NS(messages=Msgs()))


@unittest.skipUnless(HAVE_SDK, "anthropic SDK not installed")
class LLMGuardrails(unittest.TestCase):
    def run_script(self, script, turns, rid="R023"):
        os.environ.setdefault("ANTHROPIC_API_KEY", "test-not-used")
        from agent.llm_agent import LLMAgent
        from agent.session import CallSession
        s = CallSession(rid, persist_outputs=False)
        a = LLMAgent(s)
        calls = []
        a.client = fake_client(script, calls)
        a.start()
        for t in turns:
            a.turn(*t) if isinstance(t, tuple) else a.turn(t)
        results = [r["content"] for m in a.messages if m["role"] == "user" and isinstance(m["content"], list)
                   for r in m["content"]]
        return s, results, calls

    def test_history_blocked_before_verification(self):
        s, res, _ = self.run_script([[("tool", "get_recommendations", {})], [("text", "Namaste")]], [])
        self.assertIn("IDENTITY_NOT_VERIFIED", res[0])

    def test_stock_and_confirmation_enforced(self):
        script = [
            [("tool", "verify_identity", {"confirmed": True})], [("text", "Namaste")],
            [("tool", "set_order_item", {"sku_id": "P001", "qty": 50})], [("text", "Only 11")],
            [("tool", "set_order_item", {"sku_id": "P001", "qty": 11}), ("tool", "read_back_order", {}),
             ("tool", "confirm_order", {})], [("text", "Confirm?")],
            [("tool", "confirm_order", {})], [("text", "Thank you")],
        ]
        s, res, calls = self.run_script(script, ["500 ml ke 50", "11 kar do", "haan"])
        self.assertIn("EXCEEDS_STOCK", res[1])
        self.assertIn("AWAITING_RETAILER", res[4])     # cannot confirm in the same turn as the read-back
        self.assertEqual(s.record.order["lines"][0]["qty"], 11)
        self.assertEqual(calls[0]["model"], "claude-opus-5-5")

    def test_low_confidence_blocks_order_change(self):
        script = [[("tool", "verify_identity", {"confirmed": True})], [("text", "Namaste")],
                  [("tool", "set_order_item", {"sku_id": "P002", "qty": 50})], [("text", "Did you say 50?")]]
        s, res, _ = self.run_script(script, [("pachaas", 0.3)])
        self.assertIn("LOW_ASR_CONFIDENCE", res[1])
        self.assertEqual(len(s.order.lines), 0)

    def test_no_discount_tool_exists(self):
        from agent.llm_agent import TOOLS
        self.assertFalse([t for t in TOOLS if "discount" in t["name"] or "price" in t["name"]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
