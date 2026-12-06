"""Point-in-time view of a run. The only thing an operator reads at 3am."""

import json
import time


class Snapshot(object):
    def __init__(self, run_id, goal, clock=None):
        self.run_id = run_id
        self.goal = goal
        self.clock = clock
        self.built_ms = clock.now_ms() if clock else 0
        self.sections = {}

    def put(self, name, data):
        self.sections[name] = data
        return self

    def get(self, name, default=None):
        return self.sections.get(name, default)

    def to_dict(self):
        return {"run_id": self.run_id, "goal": self.goal,
                "built_ms": self.built_ms, "sections": self.sections}

    def to_json(self, indent=1):
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False,
                          default=str)

    def to_text(self):
        """Compact operator view. Widths matter: this gets read in a terminal."""
        L = ["run    %s" % self.run_id, "goal   %s" % _clip(self.goal, 96)]
        for name in ("board", "fleet", "graph", "economy", "liveness"):
            sec = self.sections.get(name)
            if not sec:
                continue
            L.append("")
            L.append("[%s]" % name)
            for k, v in sec.items():
                L.append("  %-18s %s" % (k, _fmt(v)))
        return "\n".join(L)

    def write(self, path):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(self.to_json())
        return path


def _clip(s, n):
    s = (s or "").replace("\n", " ")
    return s if len(s) <= n else s[:n - 1] + "…"


def _fmt(v):
    if isinstance(v, dict):
        return " ".join("%s=%s" % (k, v[k]) for k in sorted(v))
    if isinstance(v, float):
        return "%.4f" % (v,)
    return str(v)


def take(orch):
    """Build a Snapshot from a live orchestrator. Never raises."""
    snap = Snapshot(getattr(orch, "run_id", "local"),
                    getattr(orch, "goal", ""), getattr(orch, "clock", None))
    try:
        b = orch.backlog.stats()
        snap.put("board", {"items": b["items"],
                           "done": b["by_state"].get("done", 0),
                           "abandoned": b["by_state"].get("abandoned", 0),
                           "active": b["by_state"].get("active", 0),
                           "open": len(orch.backlog.open_items()),
                           "done_fraction": b["done_fraction"],
                           "attempts": b["attempts"]})
    except Exception:
        pass
    try:
        f = orch.lifecycle.stats()
        snap.put("fleet", f)
    except Exception:
        pass
    try:
        g = orch.store.stats()
        snap.put("graph", {"nodes": g["nodes"], "edges": g["edges"],
                           "handovers": g["by_status"].get("active", 0)
                           if False else g["by_status"].get("active", 0),
                           "title_tokens": g["tokens"]["title"],
                           "evidence_tokens": g["tokens"]["evidence"]})
    except Exception:
        pass
    try:
        e = orch.ledger.summary(orch.solved_count())
        snap.put("economy", {"usd": e["usd"], "tokens": e["tokens"],
                             "usd_per_solve": e["usd_per_solve"]})
    except Exception:
        pass
    try:
        m = orch.monitor.stats() if hasattr(orch, "monitor") else {}
        if m:
            snap.put("liveness", m)
    except Exception:
        pass
    return snap
