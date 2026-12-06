"""Inject crashes and watch the reaper keep the run alive.

    python examples/06_crash_and_recover.py
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nestbase import driver
from nestbase.telemetry.timeline import Timeline


def main():
    root = tempfile.mkdtemp(prefix="nestbase-ex6-")
    fleet, res = driver.run("flaky", ticks=400, root=root,
                            faults={"rate": 0.35, "kinds": ["crash"]})
    print("stop reason :", res.summary()["stop"])
    print("reaped      :", fleet.reaper.stats())
    print("spawns      :", fleet.lifecycle.spawn_count)
    print("recycles    :", fleet.lifecycle.recycle_count)
    print("done        :", "%d/%d" % (fleet.solved_count(),
                                      len(fleet.backlog.all())))

    print("\n--- succession chains ---")
    for pred, succ in fleet.lifecycle.succeeded[:8]:
        print("  %s -> %s" % (pred[-6:], succ[-6:]))

    print("\n--- timeline (first 20 events) ---")
    tl = Timeline(fleet.events.events)
    print(tl.render(limit=20))

    print("\n--- handover facts written by dying workers ---")
    hs = [n for n in fleet.store.all() if n.kind == "handover"]
    for n in hs[:5]:
        print("  %s %s" % (n.id, (n.summary or "")[:90]))

    print("\nEvery crash above cost one handover and one respawn; the board")
    print("kept its items because succession precedes the kill.")


if __name__ == "__main__":
    main()
