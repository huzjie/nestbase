"""Show which doctrine rule fires for each item, and why.

    python examples/04_doctrine_decisions.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nestbase.planner.backlog import Backlog, WorkItem
from nestbase.planner.doctrine import Doctrine
from nestbase.planner.priority import score_item, breakdown


def main():
    d = Doctrine(max_attempts=3, abort_if_budget_ratio=0.85,
                 rescue_window_ms=120000)
    tier = lambda item, n: ("scout" if item.difficulty <= 0.35 else
                            "general" if item.difficulty >= 0.75 else
                            "soldier")
    cases = [
        ("easy port sweep", 0.2, 0, 1.0),
        ("medium path enum", 0.5, 0, 1.0),
        ("medium path enum (2nd try)", 0.5, 1, 1.0),
        ("hard vhost correlation", 0.85, 0, 2.2),
        ("repeated failure", 0.6, 3, 1.0),
        ("partial near deadline", 0.7, 1, 1.8),
    ]
    print("%-28s %8s %8s  %-9s %s" % ("item", "score", "tier", "action",
                                      "reason"))
    print("-" * 96)
    for name, diff, attempts, value in cases:
        item = WorkItem(name, difficulty=diff, value=value)
        item.attempts = attempts
        ctx = {"budget_ratio": 0.2, "tier_for": tier, "now_ms": 0}
        if name.startswith("partial"):
            item.findings.append("half a map")
            item.state = "partial"
            ctx["deadline_left_ms"] = 60000
        dec = d.judge(item, ctx)
        print("%-28s %8.3f %8s  %-9s %s" % (
            name, score_item(item, 0), dec.tier or "-", dec.action, dec.reason))

    print("\n--- budget tail: only cheap work is admitted ---")
    item = WorkItem("hard thing", difficulty=0.9)
    dec = d.judge(item, {"budget_ratio": 0.9, "tier_for": tier})
    print("at 90%% budget:", dec.action, "-", dec.reason)

    print("\n--- scoring breakdown, term by term ---")
    item = WorkItem("medium path enum", difficulty=0.5, value=1.4)
    for k, v in breakdown(item, 0).items():
        print("  %-10s %s" % (k, v))

    print("\n--- the documented rule set ---")
    for r in Doctrine.reference_rules():
        print("  * %-18s %s" % (r.name, r.why))


if __name__ == "__main__":
    main()
