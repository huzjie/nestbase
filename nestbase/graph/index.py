"""Retrieval over the fact graph.

Two access patterns cover almost every real query:

* `recall(store, query, tier)` -- "what do we know about X", answered from
  titles first and only descending for the best few matches. This is the
  token-budget lever: a 500-node graph costs ~500 titles (~4k tokens) to scan,
  versus ~200k tokens to read whole.
* `select(store, ids, tier)` -- "expand exactly these nodes", used after a
  cheap scan decided which are worth the detail.

Scoring is deliberately lexical (idf-weighted overlap + tag boost). It is
cheap, deterministic, and -- crucially -- *not* wrong in a way that is hard to
see. An embedding retriever is a drop-in replacement behind the same signature
when the corpus warrants it.
"""

import math
import re

from nestbase.core.hashing import content_digest
from nestbase.graph.node import Tier, Status

_TOKEN = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]{1,2}")
_STOP = frozenset("""
a an the of to in on for and or is are was were be been with by at from as
that this it its into than then so if but not no do does did can could will
would should we you they he she i our their there here what which who how
""".split())


def tokenize(text):
    toks = [t for t in _TOKEN.findall((text or "").lower()) if t not in _STOP]
    # bigrams of CJK single-chars keep short Chinese queries meaningful
    out = []
    for t in toks:
        out.append(t)
        if len(t) > 2 and not t.isascii():
            for i in range(len(t) - 1):
                out.append(t[i:i + 2])
    return out


class TitleIndex:
    """Inverted index over titles (+ optional summary) for cheap scanning."""

    def __init__(self, use_summary=True):
        self.use_summary = use_summary
        self._post = {}
        self._doclen = {}
        self._built_from = 0

    def build(self, store):
        self._post.clear()
        self._doclen.clear()
        for node in store:
            self.add(node)
        self._built_from = len(store)
        return self

    def add(self, node):
        text = node.title
        if self.use_summary and node.summary:
            text = text + " " + node.summary
        toks = tokenize(text)
        self._doclen[node.id] = len(toks)
        for t in set(toks):
            self._post.setdefault(t, set()).add(node.id)

    def df(self, term):
        return len(self._post.get(term, ()))

    def idf(self, term, n_docs):
        d = self.df(term)
        return math.log((n_docs + 1.0) / (d + 0.5)) if n_docs else 0.0

    def candidates(self, terms):
        ids = set()
        for t in terms:
            ids |= self._post.get(t, set())
        return ids

    def scores(self, query, store):
        n_docs = max(1, len(self._doclen))
        qterms = set(tokenize(query))
        if not qterms:
            return {}
        out = {}
        for nid in self.candidates(qterms):
            node = store.maybe(nid)
            if node is None or not node.usable:
                continue
            text = node.title
            if self.use_summary:
                text = text + " " + node.summary
            doc = set(tokenize(text))
            hit = qterms & doc
            if not hit:
                continue
            s = sum(self.idf(t, n_docs) for t in hit)
            # coverage bonus: matching more distinct query terms beats many
            # weak matches on one frequent term
            s *= (1.0 + 0.5 * len(hit) / len(qterms))
            # normalise by length so a 300-word summary does not dominate
            s /= (1.0 + math.log1p(self._doclen.get(nid, 1)) * 0.15)
            if node.status == Status.DISPUTED:
                s *= 0.6
            s *= node.confidence
            out[nid] = s
        return out

    def __len__(self):
        return len(self._doclen)


def recall(store, query, tier=Tier.SUMMARY, limit=8, index=None,
           budget_tokens=None, min_score=0.0):
    """Answer a query at a chosen depth, respecting an optional token budget.

    Returns (nodes, report) where report records the tokens actually spent and
    how many nodes were considered -- this is what makes the cost of recall
    auditable instead of a vibe.
    """
    idx = index or TitleIndex().build(store)
    scores = idx.scores(query, store)
    ordered = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    picked, used, considered = [], 0, len(ordered)
    for nid, s in ordered:
        if len(picked) >= limit or s < min_score:
            break
        node = store.get(nid)
        cost = node.token_cost(tier)
        if budget_tokens is not None and used + cost > budget_tokens:
            continue
        used += cost
        picked.append(node)
    report = {
        "query": query, "tier": tier, "candidates": considered,
        "returned": len(picked), "tokens": used,
        "budget": budget_tokens, "used_ratio": (
            round(used / float(budget_tokens), 4) if budget_tokens else None),
        "scan_cost": sum(n.token_cost(Tier.TITLE) for n in store),
    }
    return picked, report


def select(store, node_ids, tier=Tier.EVIDENCE, depth=0):
    """Expand specific nodes (plus optionally their descendants)."""
    out = []
    for nid in node_ids:
        node = store.maybe(nid)
        if node is None:
            continue
        if depth:
            out.extend(store.subtree(nid, depth))
        else:
            out.append(node)
    report = {"nodes": len(out), "tier": tier,
              "tokens": sum(n.token_cost(tier) for n in out)}
    return out, report


def render(nodes, tier=Tier.SUMMARY, width=0, header=None):
    """Render a list of nodes as markdown for a prompt."""
    lines = []
    if header:
        lines.append(header)
        lines.append("")
    for n in nodes:
        lines.append(n.render(tier, width))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def dedupe(nodes):
    """Collapse nodes with identical digests (possible after imports)."""
    seen, out = set(), []
    for n in nodes:
        if n.digest in seen:
            continue
        seen.add(n.digest)
        out.append(n)
    return out


def remember(store, title, summary="", evidence=None, parent=None, tags=None,
             session="", role="", ts_ms=0):
    """Convenience: build a Fact, merge duplicates, return (fact, created)."""
    from nestbase.graph.node import Fact, Evidence as Ev, Provenance
    evs = []
    for e in (evidence or []):
        evs.append(e if isinstance(e, Ev) else Ev(*e))
    fact = Fact(title, summary, evs, parent, tags,
                provenance=Provenance(session, role, "caller", ts_ms))
    return store.add(fact)


def digest(text):
    return content_digest(text)
