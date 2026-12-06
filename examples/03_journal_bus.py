"""Two workers talking through a journal with independent cursors.

    python examples/03_journal_bus.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nestbase.bus.journal import Journal
from nestbase.bus.message import Message, Intent, order, report
from nestbase.bus.cursor import CursorStore
from nestbase.bus.channels import Channels
from nestbase.bus.protocol import validate


def main():
    j = Journal(None)
    ch = Channels()
    cursors = CursorStore()

    cmd, a, b = "sess_cmd", "sess_a", "sess_b"
    j.emit(order(cmd, "commander", a, "sweep ports on .11", task_id="t1",
                 priority=3))
    j.emit(order(cmd, "commander", b, "sweep ports on .12", task_id="t2",
                 priority=3))
    j.emit(report(a, "soldier", cmd, "STATUS: ok\n.11 has 22/80/8080",
                  cost=1200))
    j.emit(report(b, "soldier", cmd, "STATUS: blocked\n.12 unreachable"))

    print("journal has %d messages\n" % len(j))
    for e in j.after(0):
        print(" ", e.message.render())

    print("\n--- each worker pulls only its own orders ---")
    for sid in (a, b):
        cur = cursors.get(sid)
        mine = j.after(cur.offset, intents=[Intent.ORDER], to_me=sid)
        print("%s sees %d order(s)" % (sid[-1], len(mine)))
        if mine:
            cur.advance(mine[-1].offset, mine[-1].message.ts_ms)

    print("\n--- the commander pulls reports ---")
    cmd_cur = cursors.get(cmd)
    reps = j.after(cmd_cur.offset, intents=[Intent.REPORT])
    for e in reps:
        validate(e.message)
        print("  from %s: %s" % (e.message.sender, e.message.body.splitlines()[0]))

    print("\n--- a successor inherits the predecessor's cursor ---")
    cursors.get(a).advance(4)
    cur2 = cursors.inherit(a, "sess_a2")
    print("sess_a read to %d, successor starts at %d (re-reads nothing)" % (
        cursors.get(a).offset, cur2.offset))

    print("\n--- typed channels ---")
    print("channels:", ", ".join(ch.names() or ["(none defined yet)"]))
    t1 = ch.topic("t1")
    print("topic t1 matches %d messages" % sum(
        1 for e in j.after(0) if t1.accepts(e.message)))


if __name__ == "__main__":
    main()
