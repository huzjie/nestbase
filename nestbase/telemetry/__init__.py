"""Telemetry: what a run looks like from outside.

Deliberately plain: a line-oriented event log plus a snapshot builder. No
exporters, no OpenTelemetry dependency. The constraint that forced this was
practical -- the operator reads these files over a shaky connection, and a
single `tail -f` beats a metrics server every time something is on fire.
"""

from nestbase.telemetry.events import EventLog, Event
from nestbase.telemetry.snapshot import Snapshot
from nestbase.telemetry.timeline import Timeline

__all__ = ["EventLog", "Event", "Snapshot", "Timeline"]
