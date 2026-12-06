"""Structured handovers.

A free-text "summary so far" is the classic failure mode: it reads well and
carries nothing actionable. This parser demands five labelled lines and
degrades gracefully -- UNKNOWN is an acceptable value, silence is not, because
a successor needs to know *that* something is unknown almost as much as what
is known.
"""

import re

FIELDS = ("done", "dead_ends", "next", "traps", "refs")
_LABELS = {
    "done": ("done", "finished", "完成", "已完成", "做了"),
    "dead_ends": ("dead-end", "dead end", "dead_ends", "failed", "失败",
                  "死路", "无效"),
    "next": ("next", "next action", "下一步", "接着"),
    "traps": ("trap", "traps", "pitfall", "坑", "陷阱"),
    "refs": ("ref", "refs", "references", "引用", "参考"),
}
# Label charset must allow CJK: a fleet that works in Chinese writes
# "完成: ..." and a Latin-only pattern silently drops the whole handover.
_FIELD_RE = re.compile(
    r"^\s*(?:\d+[.)、]\s*)?([A-Za-z\-_一-鿿 ]{1,16})\s*[:：]\s*(.*)$")


class Handover(object):
    """Five-field note from a dying worker to its successor."""

    __slots__ = ("done", "dead_ends", "next", "traps", "refs", "raw",
                 "session_id", "role", "reason", "fact_id", "ref_ids", "id",
                 "suffix")

    def __init__(self, done="", dead_ends="", next="", traps="", refs="",
                 raw="", session_id="", role="", reason="", fact_id=None,
                 suffix=""):
        self.suffix = suffix
        self.done = done
        self.dead_ends = dead_ends
        self.next = next
        self.traps = traps
        self.refs = refs
        self.raw = raw or ""
        self.session_id = session_id
        self.role = role
        self.reason = reason
        self.fact_id = fact_id
        self.id = "ho_%s%s" % (session_id[-6:] or "none", suffix or "")
        self.ref_ids = [r for r in re.split(r"[,\s]+", refs or "")
                        if r.startswith("fact_")]

    # -- parsing -------------------------------------------------------
    _seq = {}

    @classmethod
    def from_reply(cls, session, reply, next_action=""):
        n = cls._seq.get(session.id, 0) + 1
        cls._seq[session.id] = n
        ho = cls(raw=reply or "", session_id=session.id, role=session.role,
                 suffix="-%02d" % n)
        cur = None
        buf = {k: [] for k in FIELDS}
        for line in (reply or "").splitlines():
            m = _FIELD_RE.match(line)
            key = _match_label(m.group(1)) if m else None
            if key:
                cur = key
                buf[cur].append(m.group(2).strip())
            elif cur:
                buf[cur].append(line.strip())
        for k in FIELDS:
            setattr(ho, k, " ".join(x for x in buf[k] if x).strip())
        if not ho.next and next_action:
            ho.next = next_action
        # A handover that is entirely empty is worse than none: say so.
        if not any([ho.done, ho.dead_ends, ho.next, ho.traps]):
            ho.reason = ho.reason or "unparseable"
        ho.ref_ids = [r for r in re.split(r"[,\s]+", ho.refs or "")
                      if r.startswith("fact_")]
        return ho

    @classmethod
    def empty(cls, session, reason=""):
        ho = cls(session_id=session.id, role=session.role, reason=reason)
        ho.done = ho.dead_ends = ho.next = ho.traps = "UNKNOWN"
        return ho

    # -- rendering -----------------------------------------------------
    def is_complete(self):
        return all(getattr(self, k) for k in FIELDS)

    def unknown_fields(self):
        return [k for k in FIELDS
                if not getattr(self, k) or getattr(self, k).upper() == "UNKNOWN"]

    def to_summary(self):
        return ("DONE=%s | DEAD-ENDS=%s | NEXT=%s | TRAPS=%s | REFS=%s" % (
            self.done or "UNKNOWN", self.dead_ends or "UNKNOWN",
            self.next or "UNKNOWN", self.traps or "UNKNOWN",
            self.refs or "none"))

    def to_prompt(self):
        """What the successor actually sees. Note the framing."""
        return (
            "## Handover from your predecessor (%s)\n"
            "You are the replacement for a worker that ran out of context. "
            "Its note is below. Treat DONE as verified, DEAD-ENDS as "
            "forbidden, NEXT as your starting point, TRAPS as a warning you "
            "will otherwise walk into.\n\n"
            "- DONE: %s\n- DEAD-ENDS (do not retry): %s\n- NEXT: %s\n"
            "- TRAPS: %s\n- REFS: %s\n" % (
                self.session_id[-6:], self.done or "UNKNOWN",
                self.dead_ends or "UNKNOWN", self.next or "UNKNOWN",
                self.traps or "UNKNOWN", self.refs or "none"))

    def token_cost(self):
        return max(1, (len(self.to_prompt()) + 3) // 4)

    def to_dict(self):
        return {k: getattr(self, k) for k in FIELDS + (
            "session_id", "role", "reason", "fact_id")}


def _match_label(word):
    w = (word or "").strip().lower().rstrip(".")
    for key, variants in _LABELS.items():
        for v in variants:
            if w == v or w.startswith(v):
                return key
    return None


class HandoverBuffer(object):
    """Keeps the last N handovers per role for audit ("who knew what, when")."""

    def __init__(self, keep=8):
        self.keep = keep
        self._by_role = {}

    def add(self, ho):
        if not ho.role:
            return ho
        bucket = self._by_role.setdefault(ho.role, [])
        bucket.append(ho)
        if len(bucket) > self.keep:
            del bucket[0:len(bucket) - self.keep]
        return ho

    def latest(self, role):
        b = self._by_role.get(role) or []
        return b[-1] if b else None

    def chain(self, role):
        return list(self._by_role.get(role, []))

    def quality(self):
        """Fraction of required fields present across all handovers."""
        rows = [ho for b in self._by_role.values() for ho in b]
        if not rows:
            return 0.0
        filled = sum(len(FIELDS) - len(ho.unknown_fields()) for ho in rows)
        return round(filled / float(len(rows) * len(FIELDS)), 4)
