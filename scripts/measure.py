"""Refresh the measured tables in README.md and INTRO.md from live runs."""

import io
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from nestbase import driver
from nestbase.orchestrator.fleet import FleetConfig


def pack_table():
    rows = []
    for pack in ("recon", "research", "saturation", "flaky"):
        f, r = driver.run(pack, ticks=500, root=tempfile.mkdtemp())
        sc = driver.score(f, r)
        rows.append((pack, sc, r.summary(), len(f.store)))
    return rows


def ctx_table(pack="recon"):
    out = []
    for lim in (5000, 6000, 6500, 12000, 260000):
        f, r = driver.run(pack, ticks=600, root=tempfile.mkdtemp(),
                          config=FleetConfig(context_limit=lim))
        sc = driver.score(f, r)
        out.append((lim, sc, f.lifecycle.recycle_count,
                    f.lifecycle.spawn_count, len(f.store)))
    return out


def handover_table(pack="research"):
    out = []
    for lim in (4000, 5000):
        base = driver.score(*driver.run(
            pack, ticks=600, root=tempfile.mkdtemp(),
            config=FleetConfig(context_limit=lim)))
        noho = driver.score(*driver.run(
            pack, ticks=600, root=tempfile.mkdtemp(),
            config=FleetConfig(context_limit=lim), recall=0.0))
        norec = driver.score(*driver.run(
            pack, ticks=600, root=tempfile.mkdtemp(),
            config=FleetConfig(context_limit=10 ** 9)))
        out.append((lim, base, noho, norec))
    return out


def main():
    p = pack_table()
    c = ctx_table()
    h = handover_table()
    lines = ["PACKS"]
    for pack, sc, s, facts in p:
        lines.append("%s|%d|%d|%.2f|%.4f|%.4f|%d|%s" % (
            pack, sc["items"], sc["verified_solved"], sc["false_rate"],
            sc["usd"], sc["usd_per_verified"], facts, s["stop"]))
    for lim, sc, rec, spawn, facts in c:
        lines.append("CTX|%d|%d|%d|%d|%d|%.4f" % (
            lim, sc["verified_solved"], sc["items"], rec, spawn,
            sc["usd_per_verified"]))
    for lim, base, noho, norec in h:
        lines.append("HO|%d|%d|%d|%d" % (lim, base["verified_solved"],
                                         noho["verified_solved"],
                                         norec["verified_solved"]))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
