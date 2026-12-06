"""Run every runnable example, skip the ones that need a live endpoint or a
long-lived server.

    python scripts/run_examples.py [-v]
"""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 09 binds an ephemeral port and shuts it down on exit, so it is runnable.
# It used to be skipped; keeping it out of the suite is how the "run_id
# hardcoded in /v1/recall" bug survived. Run everything.
SKIP = set()


def main(argv=None):
    argv = argv or sys.argv[1:]
    verbose = "-v" in argv
    ex = os.path.join(ROOT, "examples")
    files = sorted(f for f in os.listdir(ex) if f.endswith(".py"))
    failed = []
    for f in files:
        if f in SKIP:
            print("SKIP %s (needs a listener)" % f)
            continue
        path = os.path.join(ex, f)
        proc = subprocess.run([sys.executable, path], cwd=ROOT,
                              capture_output=True, text=True, timeout=600)
        ok = proc.returncode == 0
        print("%s %s" % ("OK  " if ok else "FAIL", f))
        if not ok:
            failed.append(f)
            print(proc.stdout[-1500:])
            print(proc.stderr[-1500:])
        elif verbose:
            print(proc.stdout)
    print("\n%d run, %d failed" % (len(files) - len(SKIP), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
