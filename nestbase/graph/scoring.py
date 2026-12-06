"""Ranking helpers shared by the planner and the eval suite.

Plain truth about agent memory: *recency is a bad proxy for usefulness* and so
is confidence. The scoring here is additive and every term is explainable, so
when the wrong fact surfaces you can point at the term that pushed it up.
"""

import math

from nestbase.graph.node import Tier, Status


def score_node(node, now_ms, query_terms=None, weights=None):
    w = weights or {
        "confidence": 1.0, "evidence": 0.4, "recency": 0.3,
        "centrality": 0.2, "penalty": 1.0,
    }
    s = w["confidence"] * float(node.confidence)
    # more independent evidence sources = more trustworthy
    srcs = len(set(e.ref for e in node.evidence))
    s += w["evidence"] * math.log1p(srcs)
    # half-life of 30 minutes on recency; long runs need decay or hour-1 facts
    # dominate hour-9 decisions
    age_min = max(0.0, (now_ms - node.provenance.ts_ms) / 60000.0)
    s += w["recency"] * math.exp(-age_min / 30.0)
    s += w["centrality"] * math.log1p(len(node.children))
    if node.status == Status.DISPUTED:
        s -= w["penalty"] * 0.5
    elif not node.usable:
        s -= w["penalty"] * 2.0
    return s


def rank(nodes, now_ms, query_terms=None, top=None):
    scored = [(score_node(n, now_ms, query_terms), n) for n in nodes]
    scored.sort(key=lambda kv: (-kv[0], kv[1].id))
    out = scored[:top] if top else scored
    return [(round(s, 4), n) for s, n in out]


def explain(node, now_ms):
    """Human-readable term-by-term breakdown, for when ranking surprises you."""
    age_min = max(0.0, (now_ms - node.provenance.ts_ms) / 60000.0)
    return {
        "id": node.id, "title": node.title, "status": node.status,
        "confidence_term": round(float(node.confidence), 4),
        "evidence_term": round(math.log1p(
            len(set(e.ref for e in node.evidence))), 4),
        "recency_term": round(math.exp(-age_min / 30.0), 4),
        "age_minutes": round(age_min, 2),
        "centrality_term": round(math.log1p(len(node.children)), 4),
        "children": len(node.children),
    }
