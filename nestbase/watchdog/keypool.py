"""Credential rotation.

Providers rate-limit by key, and a fleet burns keys faster than a single agent
does. The rule that matters: a key that returned 429 is *cooled down*, not
discarded -- most limits reset in minutes, and permanently dropping a key is
how a fleet runs out of capacity mid-run with a pooled budget it never used.

State per key is a small machine: READY -> COOLING -> READY, or -> DEAD on a
hard auth failure (401/403), which is not retryable and must not be retried.
"""


class KeyState(object):
    READY = "ready"
    COOLING = "cooling"
    DEAD = "dead"


class KeyPool(object):
    def __init__(self, keys, cooldown_ms=60000, now_ms=0):
        self._rows = []
        for i, k in enumerate(keys or []):
            self._rows.append({"id": "key%d" % (i,), "secret": k,
                               "state": KeyState.READY, "until_ms": 0,
                               "uses": 0, "errors": 0})
        self.cooldown_ms = int(cooldown_ms)
        self._cursor = 0

    def __len__(self):
        return len(self._rows)

    def acquire(self, now_ms):
        """Round-robin over READY keys; refresh cooled ones whose time is up."""
        if not self._rows:
            return None
        n = len(self._rows)
        for step in range(n):
            row = self._rows[(self._cursor + step) % n]
            if row["state"] == KeyState.COOLING and now_ms >= row["until_ms"]:
                row["state"] = KeyState.READY
            if row["state"] == KeyState.READY:
                self._cursor = (self._cursor + step + 1) % n
                row["uses"] += 1
                return row
        return None

    def penalise(self, key_id, now_ms, status=429):
        for row in self._rows:
            if row["id"] != key_id:
                continue
            row["errors"] += 1
            if status in (401, 403):
                row["state"] = KeyState.DEAD
            else:
                row["state"] = KeyState.COOLING
                row["until_ms"] = now_ms + self.cooldown_ms
            return row
        return None

    def revive(self, key_id):
        for row in self._rows:
            if row["id"] == key_id and row["state"] != KeyState.DEAD:
                row["state"] = KeyState.READY
                row["until_ms"] = 0
                return row
        return None

    def healthy(self):
        return [r["id"] for r in self._rows if r["state"] == KeyState.READY]

    def stats(self):
        by_state = {}
        for r in self._rows:
            by_state[r["state"]] = by_state.get(r["state"], 0) + 1
        return {"keys": len(self._rows), "by_state": by_state,
                "uses": sum(r["uses"] for r in self._rows),
                "errors": sum(r["errors"] for r in self._rows),
                "cooldown_ms": self.cooldown_ms}

    def redacted(self):
        """Diagnostics without secrets. Always use this in logs."""
        def mask(s):
            return (s[:3] + "..." + s[-2:]) if s and len(s) > 6 else "***"
        return [{"id": r["id"], "key": mask(r["secret"]),
                 "state": r["state"], "uses": r["uses"]} for r in self._rows]
