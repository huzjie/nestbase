"""Item scoring -- small, explainable, tunable.

Ordering rule that actually matters in practice: **cheap-and-certain first**,
not highest-value first. Banking ten small wins in the first hour funds the
expensive attempt in hour five; doing the expensive one first risks ending with
nothing and no budget to try the small ones.

So value enters linearly, difficulty enters as a cost divisor, and a failure
penalty grows with attempts. The stop-loss threshold lives in doctrine, not
here -- scoring should never decide policy.
"""


def urgency(item, now_ms, horizon_ms=3600000):
    """0..1 ramp as the deadline approaches. No deadline -> 0."""
    if not item.deadline_ms:
        return 0.0
    left = item.deadline_ms - now_ms
    if left <= 0:
        return 1.0
    return max(0.0, min(1.0, 1.0 - left / float(horizon_ms)))


def score_item(item, now_ms, weights=None):
    w = weights or {"value": 1.0, "ease": 0.8, "urgency": 0.6,
                    "failure": 0.5, "partial": 0.3}
    ease = 1.0 - min(1.0, max(0.0, item.difficulty))
    s = w["value"] * item.value
    s += w["ease"] * ease
    s += w["urgency"] * urgency(item, now_ms)
    # each prior attempt lowers the score: repeated failure is information
    s -= w["failure"] * (item.attempts ** 1.35) * 0.35
    # a partial result is already-paid value: finishing it is cheap
    if item.state == "partial":
        s += w["partial"]
    if item.state == "blocked":
        s -= 3.0
    return round(s, 4)


def order(items, now_ms, weights=None):
    return sorted(items, key=lambda i: (-score_item(i, now_ms, weights), i.id))


def breakdown(item, now_ms):
    return {"id": item.id, "title": item.title, "state": item.state,
            "attempts": item.attempts,
            "value": round(item.value, 3),
            "ease": round(1.0 - item.difficulty, 3),
            "urgency": round(urgency(item, now_ms), 3),
            "score": score_item(item, now_ms)}
