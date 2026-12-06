"""Liveness: the part everyone forgets until hour four.

Three independent failures kill a long run, and each needs a different,
*dumb* mechanism:

  crash            heartbeat stops          -> reaper respawns with handover
  key exhaustion   provider returns 429     -> key pool rotates
  clock            budget or deadline hits  -> quota cuts off new work

None of these need a model. That is the design point: the thing watching your
agents must be dumber and more reliable than the agents. A watchdog that needs
an LLM to decide "is this alive" has imported the exact failure it monitors.
"""

from nestbase.watchdog.heartbeat import Heartbeat, HeartbeatMonitor
from nestbase.watchdog.reaper import Reaper, ReapPolicy
from nestbase.watchdog.keypool import KeyPool, KeyState
from nestbase.watchdog.quota import Quota, QuotaVerdict

__all__ = ["Heartbeat", "HeartbeatMonitor", "Reaper", "ReapPolicy",
           "KeyPool", "KeyState", "Quota", "QuotaVerdict"]
