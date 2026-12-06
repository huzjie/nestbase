"""Workers are sessions, not objects.

The original insight behind this design (and the reason `spawn` is a verb here)
is that a long-horizon agent fleet needs *process semantics*, not object
semantics:

* an object lives exactly as long as the program that holds it, so "an agent
  died and a replacement took over" is unimplementable;
* a session has an identity, a lifetime, a log, and a successor. Succession is
  the whole point: at hour 6 every worker in a real run has been recycled at
  least once, and the ones that survive are the ones whose successor inherited
  a written handover.

So `spawn` returns a `Session` handle that can be *dead* while still being
readable, and every role takes a `handover` from its predecessor.
"""

from nestbase.worker.session import Session, SessionState, Turn
from nestbase.worker.launcher import Launcher, SimLauncher, SubprocessLauncher
from nestbase.worker.lifecycle import Lifecycle, budget_for_turns
from nestbase.worker.handover import Handover, HandoverBuffer
from nestbase.worker.registry import SessionRegistry

__all__ = [
    "Session", "SessionState", "Turn", "Launcher", "SimLauncher",
    "SubprocessLauncher", "Lifecycle", "budget_for_turns",
    "Handover", "HandoverBuffer", "SessionRegistry",
]
