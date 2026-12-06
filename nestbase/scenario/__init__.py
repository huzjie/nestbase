"""Scenario scripts: a worker brain that is deterministic and honest.

Why a scripted worker instead of calling a model? Because every number in this
project's report has to be *reproducible*, and an LLM in the loop makes that
impossible: the same orchestration change moves the score by more than the
orchestration is worth. The script encodes the thing we actually want to
measure -- "does a given handover/recycle/escalation policy preserve results
under saturation and crashes" -- with the model quality held fixed.

The script models a worker with four knobs, all in [0, 1]:

  skill        chance of finding the answer at all
  recall       how much of the predecessor handover it actually applies
  honesty      chance of reporting a blocker instead of a false success
  saturation   tokens consumed per turn relative to a baseline

`SimLauncher` calls `plan(session, prompt, hint)`; the script decides the
reply, and -- crucially -- it decides based on *real* information: the item's
difficulty, the number of prior attempts, and the handover it received. That
is what makes recycle/escalation measurable rather than decorative.
"""

from nestbase.scenario.packs import PACKS, get_pack
from nestbase.scenario.script import Script, WorkerProfile, Outcome
from nestbase.scenario.synth import synth_items, SYNTH_KINDS
from nestbase.scenario.events import FailureInjector, FaultKind

__all__ = ["PACKS", "get_pack", "Script", "WorkerProfile", "Outcome",
           "synth_items", "SYNTH_KINDS", "FailureInjector", "FaultKind"]
