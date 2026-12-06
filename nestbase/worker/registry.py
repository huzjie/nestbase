"""A flat, file-backed session registry.

Why a registry at all when `Lifecycle.sessions` already holds the objects?
Because the process that reads the registry is often *not* the process that
wrote it -- the watchdogs, the report generator and the operator's `status`
command all run as separate short-lived processes against the same run
directory. Files are the only shared state that survives all of them.
"""

import json
import os

from nestbase.core.paths import ensure_dir, atomic_write


class SessionRegistry(object):
    def __init__(self, home):
        self.home = home
        self.path = os.path.join(home.run_dir, "sessions.json")
        self._rows = {}

    def load(self):
        if os.path.exists(self.path):
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self._rows = dict((r["id"], r) for r in data.get("sessions", []))
        return self

    def upsert(self, session):
        self._rows[session.id] = session.to_dict()
        return self

    def all(self):
        return list(self._rows.values())

    def living(self):
        return [r for r in self._rows.values()
                if r["state"] not in ("dead", "reaped", "done")]

    def by_role(self, role):
        return [r for r in self._rows.values() if r["role"] == role]

    def flush(self):
        ensure_dir(os.path.dirname(self.path))
        atomic_write(self.path, json.dumps(
            {"sessions": sorted(self._rows.values(), key=lambda r: r["born_ms"])},
            indent=1, ensure_ascii=False))
        return self.path

    def stale(self, now_ms, ttl_ms):
        """Living rows whose heartbeat is older than ttl (needs a reaper)."""
        out = []
        for r in self._rows.values():
            if r["state"] in ("dead", "reaped", "done"):
                continue
            hb = r.get("heartbeat_ms") or r.get("born_ms", 0)
            if now_ms - hb > ttl_ms:
                out.append(r)
        return out
