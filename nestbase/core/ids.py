"""Identifier helpers.

IDs are the join key between three independent stores (graph, journal,
session registry). They are therefore *self-describing*: the prefix tells you
which store owns the record, so a stray id in a log line is traceable without
a lookup table.
"""

import hashlib
import re

_ALPHABET = "bcdfghjklmnpqrstvwxyz23456789"  # no vowels, no 0/1: log-safe
_PREFIXES = ("fact", "sess", "msg", "task", "job", "prop", "key")
_RE_ID = re.compile(r"^([a-z]{3,4})_([a-z0-9]{10,32})$")


def short_id(prefix, seed, length=12):
    """Deterministic, alphabetic id derived from a seed string."""
    if prefix not in _PREFIXES:
        raise ValueError("unknown id prefix: %r" % (prefix,))
    h = hashlib.sha256(("%s\x1f%s" % (prefix, seed)).encode("utf-8")).digest()
    out = []
    for i in range(length):
        out.append(_ALPHABET[h[i] % len(_ALPHABET)])
    return "%s_%s" % (prefix, "".join(out))


def new_id(prefix, nonce):
    """Fresh id for a record with no natural identity (a session, a message)."""
    return short_id(prefix, nonce, length=14)


def parse_id(value):
    """Split an id into (prefix, body); raise ValueError when malformed."""
    m = _RE_ID.match(value or "")
    if not m:
        raise ValueError("malformed id: %r" % (value,))
    return m.group(1), m.group(2)


def slugify(text, max_len=48):
    """Lowercase, hyphenated, ascii-ish slug. Used for goal-derived filenames."""
    out, prev_dash = [], False
    for ch in (text or ""):
        if ch.isalnum():
            out.append(ch.lower())
            prev_dash = False
        elif ch.isspace() or ch in "-_/\\:.,;()[]{}":
            if out and not prev_dash:
                out.append("-")
                prev_dash = True
        # everything else is dropped
    s = "".join(out).strip("-")
    return (s[:max_len].rstrip("-") or "unnamed")
