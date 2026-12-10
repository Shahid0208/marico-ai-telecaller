"""Generate today's prioritised call list -> outputs/call_plan.csv"""
import csv
import os
from dataclasses import asdict

from agent.logic import call_plan
from agent.order import OUT_DIR


def main():
    rows = call_plan()
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, "call_plan.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(asdict(rows[0]).keys()))
        w.writeheader()
        for r in rows:
            w.writerow(asdict(r))
    counts = {}
    for r in rows:
        counts[r.decision] = counts.get(r.decision, 0) + 1
    print(f"wrote {path}")
    for k, v in counts.items():
        print(f"  {k}: {v}")
    print("top 10:")
    for r in rows[:10]:
        print(f"  {r.retailer_id} {r.name:28s} due={r.due_ratio:<5} exp=Rs{r.expected_order_value:<6} "
              f"window={r.call_window} prio={r.priority}")


if __name__ == "__main__":
    main()
