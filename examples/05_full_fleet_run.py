"""Run a whole fleet end to end and print the operator snapshot.

    python examples/05_full_fleet_run.py [pack]
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nestbase import driver
from nestbase.orchestrator.report import build_report
from nestbase.telemetry.snapshot import take


def main():
    pack = sys.argv[1] if len(sys.argv) > 1 else "recon"
    root = tempfile.mkdtemp(prefix="nestbase-ex5-")
    fleet, res = driver.run(pack, ticks=400, root=root)
    paths = driver.artifacts(fleet, res)

    print("=" * 72)
    print("pack:", pack, " run:", fleet.run_id)
    print("=" * 72)
    print(res.summary_debug() if hasattr(res, "summary_debug") else
          "\n".join("%-20s %s" % kv for kv in sorted(res.summary().items())))

    print("\n--- honest scoreboard ---")
    for k, v in sorted(driver.score(fleet, res).items()):
        print("%-20s %s" % (k, v))

    print("\n--- operator snapshot ---")
    print(take(fleet).to_text())

    print("\n--- artifacts ---")
    for k, v in sorted(paths.items()):
        print("  %-9s %s" % (k, v))

    print("\n--- first 40 lines of report.md ---")
    print("\n".join(build_report(fleet, res).splitlines()[:40]))


if __name__ == "__main__":
    main()
