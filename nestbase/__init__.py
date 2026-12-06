"""nestbase - layered fact-graph collaboration substrate for long-horizon agents.

Three primitives, deliberately small:

    spawn   -> a worker is a *process with a session*, not an object in memory
    say     -> workers talk through a journal that survives their death
    recall  -> knowledge lives in a three-tier fact graph: title/summary/evidence

Everything else (routing, watchdogs, budgets, orchestration) is built on top.
Standard library only. No network required to run the reference scenarios.
"""

__version__ = "1.0.0"
__all__ = [
    "spawn", "fact", "orchestrator", "graph", "worker", "router",
    "watchdog", "economy", "protocol", "telemetry", "cli", "server",
]

# Package layout (kept importable as a flat namespace of submodules):
#   nestbase.core.*      primitives: ids, clock, hash, errors, paths
#   nestbase.graph.*     three-tier fact graph: node, store, index, migrate
#   nestbase.worker.*    session lifecycle: session, launcher, lifecycle
#   nestbase.bus.*       speech: journal, message, channels
#   nestbase.planner.*   scheduling: backlog, doctrine, dispatcher
#   nestbase.watchdog.*  liveness: heartbeat, reaper, keypool, quota
#   nestbase.economy.*   token accounting: ledger, budget, tiers
#   nestbase.eval.*      scoring: suite, rubric, report
