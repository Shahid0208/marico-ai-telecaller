"""Text-mode call simulator.

    python cli.py R023            # offline engine
    python cli.py R023 --llm      # Claude engine (needs Anthropic credentials)

Prefix a line with '~' to simulate low speech-recognition confidence.
"""
import argparse
import json

from agent import make_agent
from agent.session import CallSession, DoNotCallError


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("retailer_id")
    ap.add_argument("--llm", action="store_true")
    args = ap.parse_args()
    try:
        s = CallSession(args.retailer_id.upper())
    except DoNotCallError as e:
        print("BLOCKED:", e)
        return
    agent = make_agent(s, "llm" if args.llm else "rule")
    print(f"--- {s.retailer.name} ({s.retailer.language}, {s.retailer.distributor_id}) | engine: {s.record.mode}")
    print("AGENT:", agent.start())
    while not s.ended:
        try:
            text = input("RETAILER: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        conf = 1.0
        if text.startswith("~"):
            text, conf = text[1:], 0.4
        print("AGENT:", agent.turn(text, conf))
    if not s.ended:
        s.end("NO_ORDER")
    print("\n=== CALL RECORD ===")
    print(json.dumps({"outcome": s.record.outcome, "order": s.record.order, "callbacks": s.record.callbacks,
                      "escalations": s.record.escalations, "complaints": s.record.complaints,
                      "insights": s.record.insights, "do_not_call": s.record.do_not_call}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
