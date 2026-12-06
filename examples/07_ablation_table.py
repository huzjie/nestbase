"""Reproduce the ablation table from the README.

    python examples/07_ablation_table.py
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nestbase import driver
from nestbase.orchestrator.fleet import FleetConfig
from nestbase.scenario.script import WorkerProfile


def main():
    root = tempfile.mkdtemp(prefix="nestbase-ex7-")
    cases = [
        ("baseline", {}),
        ("no-handover", {"recall": 0.0}),
        ("no-recycle", {"config": FleetConfig(context_limit=10 ** 9)}),
        ("weak-brain", {"profile": WorkerProfile(skill=0.35)}),
        ("dishonest", {"profile": WorkerProfile(honesty=0.1)}),
    ]
    base = None
    print("%-14s %6s %7s %8s %9s" % ("case", "done", "delta", "false", "usd"))
    print("-" * 50)
    for name, kw in cases:
        fleet, res = driver.run("recon", ticks=400, root=root, **kw)
        sc = driver.score(fleet, res)
        if base is None:
            base = sc["verified_solved"]
        print("%-14s %6d %+7d %8.2f %9.4f" % (
            name, sc["verified_solved"], sc["verified_solved"] - base,
            sc["false_rate"], sc["usd"]))

    print("\nNow the same table with a deliberately tiny context window")
    print("(recycling actually fires):")
    print("%-14s %6s %7s %8s %9s" % ("case", "done", "delta", "recycled",
                                     "usd"))
    print("-" * 50)
    for name, kw in cases[:3]:
        kw = dict(kw)
        if "config" not in kw:
            kw["config"] = FleetConfig(context_limit=6000)
        fleet, res = driver.run("recon", ticks=400, root=root, **kw)
        sc = driver.score(fleet, res)
        print("%-14s %6d %7s %8d %9.4f" % (
            name, sc["verified_solved"], "-", fleet.lifecycle.recycle_count,
            sc["usd"]))


if __name__ == "__main__":
    main()
