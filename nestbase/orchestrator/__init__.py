"""The composition root.

Everything below this line is a library of parts; this package wires them into
a running fleet. It is deliberately the *only* place where lifecycle, planner,
bus, graph, economy and watchdog know about each other, because the alternative
(mutual imports) makes any one of them untestable.
"""

from nestbase.orchestrator.fleet import Fleet, FleetConfig
from nestbase.orchestrator.sink import Sink
from nestbase.orchestrator.runner import Runner, RunResult
from nestbase.orchestrator.report import build_report

__all__ = ["Fleet", "FleetConfig", "Sink", "Runner", "RunResult",
           "build_report"]
