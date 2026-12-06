"""Scheduling.

Three pieces, in dependency order:

  backlog     what work exists, its state, and why it is not being done
  doctrine    the standing rules (cheapest-first, stop-loss, tier ladder)
  dispatcher  the loop that picks work and hands it to a session

The interesting part is doctrine, because doctrine is where most multi-agent
systems silently lose. A commander with no explicit stop-loss rule will spend
the last two hours of a budget on a task that has already failed three times;
a commander with no tier ladder will send a hard target to the cheap model
forever and conclude "the cheap model is bad" when the real finding is "the
escalation rule was missing".
"""

from nestbase.planner.backlog import Backlog, WorkItem, ItemState
from nestbase.planner.doctrine import Doctrine, Rule, Decision
from nestbase.planner.dispatcher import Dispatcher, Assignment
from nestbase.planner.priority import score_item, urgency

__all__ = [
    "Backlog", "WorkItem", "ItemState", "Doctrine", "Rule", "Decision",
    "Dispatcher", "Assignment", "score_item", "urgency",
]
