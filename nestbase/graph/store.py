"""Append-only fact store with in-memory index.

Persistence model: every mutation is appended to `facts.jsonl` as a small
event record, then applied to the in-memory dicts. Replay rebuilds state.
This is deliberately the same trick as an event-sourced ledger, and it buys
three properties a plain dict-of-nodes cannot:

  * a killed process loses at most the last line (torn writes are skipped);
  * the *history* of a fact (disputed, then retracted) is recoverable, which
    is exactly what you need to diagnose a bad day;
  * `graph/index.json` can be deleted at any time -- it is derived.
"""

import os

from nestbase.core.errors import NodeNotFound, CycleError
from nestbase.core.hashing import content_digest
from nestbase.core.paths import append_jsonl, read_jsonl, atomic_write
from nestbase.graph.node import Fact, Status, Tier


class FactStore:
    """In-memory graph + append-only event log."""

    def __init__(self, path=None, autoload=True):
        self.path = path
        self._nodes = {}
        self._by_digest = {}
        self._events = 0
        self._seq = 0
        self._dirty = False
        if path and autoload:
            self.load()

    # -- construction --------------------------------------------------
    def load(self):
        self._nodes.clear()
        self._by_digest.clear()
        self._seq = 0
        for rec in read_jsonl(self.path):
            self._apply(rec, replay=True)
        return self

    def replay_log(self):
        """Return the raw event list (diagnostics only)."""
        return read_jsonl(self.path) if self.path else []

    def _emit(self, event):
        if self.path:
            append_jsonl(self.path, event)
        self._events += 1

    def _apply(self, ev, replay=False):
        kind = ev.get("op")
        if kind == "add":
            f = Fact.from_dict(ev["fact"])
            self._nodes[f.id] = f
            self._by_digest.setdefault(f.digest, f.id)
            if f.parent and f.parent in self._nodes:
                kids = self._nodes[f.parent].children
                if f.id not in kids:
                    kids.append(f.id)
        elif kind == "status":
            node = self._nodes.get(ev["id"])
            if node is not None:
                node.status = ev["status"]
                node.revision += 1
        elif kind == "update":
            node = self._nodes.get(ev["id"])
            if node is not None:
                node.summary = ev.get("summary", node.summary)
                node.confidence = ev.get("confidence", node.confidence)
                node.tags = ev.get("tags", node.tags)
                node.provenance = node.provenance.__class__.from_dict(
                    ev.get("provenance", node.provenance.to_dict()))
                node.revision += 1
        elif kind == "link":
            child = self._nodes.get(ev["child"])
            parent = self._nodes.get(ev["parent"])
            if child is not None and parent is not None:
                child.parent = parent.id
                if child.id not in parent.children:
                    parent.children.append(child.id)
        elif kind == "digest":
            self._by_digest[ev["digest"]] = ev["id"]
        if not replay:
            self._seq = max(self._seq, int(ev.get("seq", 0)))

    # -- mutation ------------------------------------------------------
    def add(self, fact):
        """Insert or merge a fact. Returns (fact, created)."""
        existing = self._by_digest.get(fact.digest)
        if existing and existing in self._nodes:
            return self.merge(existing, fact), False
        fact.id = fact.id or "fact_%s" % (content_digest(fact.title)[:12],)
        if fact.parent and fact.parent not in self._nodes:
            raise NodeNotFound(fact.parent)
        self._seq += 1
        self._emit({"op": "add", "seq": self._seq, "fact": fact.to_dict()})
        self._apply({"op": "add", "fact": fact.to_dict()}, replay=True)
        if self.path is None:
            self._seq = self._seq
        self._by_digest[fact.digest] = fact.id
        return fact, True

    def merge(self, existing_id, incoming):
        """Same content asserted twice: keep one node, union evidence.

        Merging rather than duplicating is what keeps the ~26k-token context
        from filling with five spellings of the same finding.
        """
        node = self._nodes[existing_id]
        known = set(e.ref for e in node.evidence)
        added = False
        for e in incoming.evidence:
            if e.ref not in known:
                node.evidence.append(e)
                added = True
        if incoming.summary and len(incoming.summary) > len(node.summary):
            node.summary = incoming.summary
            added = True
        self._by_digest.setdefault(node.digest, node.id)
        if not added:
            return node
        self._seq += 1
        self._emit({"op": "update", "seq": self._seq, "id": node.id,
                    "summary": node.summary,
                    "confidence": node.confidence, "tags": node.tags,
                    "provenance": node.provenance.to_dict()})
        node.revision += 1
        return node

    def set_status(self, node_id, status, reason=""):
        if status == Status.ACTIVE or status in (
                Status.DISPUTED, Status.RETRACTED, Status.SUPERSEDED):
            pass
        node = self.get(node_id)
        self._seq += 1
        self._emit({"op": "status", "seq": self._seq, "id": node_id,
                    "status": status, "reason": reason})
        self._apply({"op": "status", "id": node_id, "status": status},
                    replay=True)
        return node

    def retract(self, node_id, reason):
        return self.set_status(node_id, Status.RETRACTED, reason)

    def dispute(self, node_id, reason):
        return self.set_status(node_id, Status.DISPUTED, reason)

    def link(self, parent_id, child_id):
        if self.get(parent_id).id == self.get(child_id).id:
            raise CycleError([parent_id, child_id])
        if self._reaches(child_id, parent_id):
            raise CycleError([parent_id, child_id, parent_id])
        self._seq += 1
        self._emit({"op": "link", "seq": self._seq,
                    "parent": parent_id, "child": child_id})
        self._apply({"op": "link", "parent": parent_id, "child": child_id},
                    replay=True)
        return self.get(child_id)

    def _reaches(self, start, target):
        stack, seen = [start], set()
        while stack:
            cur = stack.pop()
            if cur == target:
                return True
            if cur in seen:
                continue
            seen.add(cur)
            node = self._nodes.get(cur)
            if node:
                stack.extend(node.children)
        return False

    # -- reads ---------------------------------------------------------
    def get(self, node_id):
        node = self._nodes.get(node_id)
        if node is None:
            raise NodeNotFound(node_id)
        return node

    def maybe(self, node_id):
        return self._nodes.get(node_id)

    def by_digest(self, digest):
        nid = self._by_digest.get(digest)
        return self._nodes.get(nid) if nid else None

    def all(self):
        return list(self._nodes.values())

    def usable(self):
        return [n for n in self._nodes.values() if n.usable]

    def roots(self):
        return [n for n in self._nodes.values() if not n.parent]

    def children_of(self, node_id):
        node = self.get(node_id)
        return [self._nodes[c] for c in node.children if c in self._nodes]

    def subtree(self, node_id, max_depth=99):
        out, stack = [], [(self.get(node_id), 0)]
        while stack:
            node, d = stack.pop()
            out.append(node)
            if d < max_depth:
                for c in node.children:
                    if c in self._nodes:
                        stack.append((self._nodes[c], d + 1))
        return out

    def ancestors(self, node_id):
        out, cur, guard = [], self.get(node_id).parent, set()
        while cur and cur not in guard:
            guard.add(cur)
            node = self._nodes.get(cur)
            if node is None:
                break
            out.append(node)
            cur = node.parent
        return out

    # -- stats ---------------------------------------------------------
    def stats(self):
        nodes = self.all()
        by_status = {}
        for n in nodes:
            by_status[n.status] = by_status.get(n.status, 0) + 1
        cost = {t: sum(n.token_cost(t) for n in nodes) for t in Tier.ORDER}
        return {
            "nodes": len(nodes),
            "edges": sum(len(n.children) for n in nodes),
            "by_status": by_status,
            "digest_collisions": len(nodes) - len(self._by_digest),
            "tokens": cost,
            "events": self._events,
        }

    def write_index(self, path):
        """Derived index: title -> id. Rebuildable, so replacing is safe."""
        import json as _json
        idx = {n.title.lower(): n.id for n in self._nodes.values()}
        atomic_write(path, _json.dumps(idx, indent=1, ensure_ascii=False,
                                       sort_keys=True))
        return path

    def __len__(self):
        return len(self._nodes)

    def __iter__(self):
        return iter(self._nodes.values())
