"""Exception hierarchy.

Rule of thumb used across this package: anything that represents *expected*
operational trouble (a session died, a budget ran out, a node was missing)
gets a dedicated exception class. Programming errors stay as ValueError /
TypeError so they are not accidentally swallowed by an `except NestError`.
"""


class NestError(Exception):
    """Base class for every operational error raised by nestbase."""


class ConfigError(NestError):
    """Configuration is missing or internally inconsistent."""


class GraphError(NestError):
    """The fact graph rejected an operation."""


class NodeNotFound(GraphError):
    """A referenced fact node does not exist (or was pruned)."""

    def __init__(self, node_id):
        super().__init__("fact node not found: %s" % (node_id,))
        self.node_id = node_id


class CycleError(GraphError):
    """An edge would create a cycle in a hierarchy that must stay acyclic."""

    def __init__(self, path):
        super().__init__("cycle detected: %s" % (" -> ".join(path),))
        self.path = list(path)


class BudgetExceeded(NestError):
    """A token / dollar / wall-clock budget was exhausted."""

    def __init__(self, scope, used, limit):
        super().__init__(
            "budget exceeded for %s: used=%s limit=%s" % (scope, used, limit))
        self.scope, self.used, self.limit = scope, used, limit


class SessionLost(NestError):
    """A worker session vanished (crash, reap, or explicit kill)."""

    def __init__(self, session_id, reason=""):
        super().__init__("session lost: %s %s" % (session_id, reason))
        self.session_id, self.reason = session_id, reason


class ProtocolError(NestError):
    """A message on the bus did not satisfy the declared schema."""


class Rejected(NestError):
    """A work item was refused by doctrine (budget, duplicate, blocked)."""
