"""Grading a run on properties, not on one number.

Four properties, each with a pass threshold. The point of separating them is
that a fleet can improve on one and regress on another, and a single blended
score would hide exactly that (the same reason the graph keeps status separate
from confidence).
"""

from nestbase.planner.backlog import ItemState


class Rubric(object):
    def __init__(self, min_verified_ratio=0.5, max_false_rate=0.25,
                 max_usd_per_solve=30.0, require_handover_complete=True,
                 max_recycle_churn=2.5):
        self.min_verified_ratio = min_verified_ratio
        self.max_false_rate = max_false_rate
        self.max_usd_per_solve = max_usd_per_solve
        self.require_handover_complete = require_handover_complete
        self.max_recycle_churn = max_recycle_churn

    def grade(self, fleet, res):
        from nestbase import driver
        sc = driver.score(fleet, res)
        items = max(1, sc["items"])
        checks = []
        checks.append(("verified_ratio", sc["verified_solved"] / float(items),
                       self.min_verified_ratio, ">="))
        checks.append(("false_rate", sc["false_rate"], self.max_false_rate,
                       "<="))
        ups = sc["usd_per_verified"] or 0.0
        checks.append(("usd_per_solve", ups, self.max_usd_per_solve, "<="))
        churn = fleet.lifecycle.recycle_count / float(max(
            1, len(fleet.backlog.all())))
        checks.append(("recycle_churn", churn, self.max_recycle_churn, "<="))
        hs = [n for n in fleet.store.all() if n.kind == "handover"]
        if self.require_handover_complete and hs:
            filled = sum(1 for n in hs for k in ("DONE=", "DEAD-ENDS=", "NEXT=",
                                                 "TRAPS=", "REFS=")
                         if k in (n.summary or ""))
            checks.append(("handover_fields", filled / float(len(hs) * 5),
                           0.8, ">="))
        rows = []
        for name, val, thr, op in checks:
            ok = val >= thr if op == ">=" else val <= thr
            rows.append({"check": name, "value": round(val, 4),
                         "threshold": thr, "op": op, "ok": ok})
        return {"passed": all(r["ok"] for r in rows), "checks": rows,
                "score": sc}


def grade_run(fleet, res, rubric=None):
    return (rubric or Rubric()).grade(fleet, res)
