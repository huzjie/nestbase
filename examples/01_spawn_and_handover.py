"""Spawn a worker, saturate it, recycle it, and read the handover.

    python examples/01_spawn_and_handover.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nestbase.core.clock import FakeClock
from nestbase.graph.store import FactStore
from nestbase.worker.launcher import SimLauncher
from nestbase.worker.lifecycle import Lifecycle
from nestbase.worker.session import SessionState


def script(session, prompt, hint):
    if (hint or {}).get("purpose") == "handover":
        return {"reply": "1. DONE: /admin found, 200\n"
                         "2. DEAD-ENDS: sqli on login\n"
                         "3. NEXT: enumerate /api/v1\n"
                         "4. TRAPS: 403 looks like block\n"
                         "5. REFS: none"}
    return {"reply": "STATUS: ok\nswept ports", "saturate_after": 9000}


def main():
    clock = FakeClock()
    store = FactStore()
    life = Lifecycle(SimLauncher(script, clock), store, clock,
                     context_limit=20000)
    sess = life.spawn("soldier", "soldier")
    print("spawned %s occupancy=%.2f" % (sess.id, sess.occupancy))
    for i in range(3):
        life.launcher.send(sess, "TASK: ports %d" % i)
        print("  turn %d -> occupancy=%.2f state=%s" % (
            i + 1, sess.occupancy, sess.state))

    print("\nsaturated:", sess.state == SessionState.SATURATED)
    succ, ho, node = life.recycle(sess, "enumerate /api/v1")
    print("predecessor: %s dead=%s" % (sess.id, not sess.alive()))
    print("successor  : %s inherited=%s" % (succ.id, bool(succ.handover_in)))
    print("handover fact: %s" % (node.id,))
    print("\n--- handover as the successor sees it ---")
    print(ho.to_prompt())
    print("graph now holds %d facts, %d handover(s)" % (
        len(store), len([n for n in store.all() if n.kind == "handover"])))


if __name__ == "__main__":
    main()
