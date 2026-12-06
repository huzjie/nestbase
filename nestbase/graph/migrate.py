"""Export / import / verify the fact graph as a portable bundle.

Needed the moment you want to (a) hand a run's knowledge to a fresh run,
(b) diff two runs, or (c) ship a "seed knowledge" pack with an operator
playbook. A bundle is a single JSON object with a content hash over the
canonical node ordering, so imports can be verified rather than trusted.
"""

import json

from nestbase.core.hashing import content_digest
from nestbase.graph.node import Fact, Tier

FORMAT = "nestbase.graph.bundle/1"


def _canonical(nodes):
    return sorted(({"id": n.id, "title": n.title, "summary": n.summary,
                    "status": n.status, "parent": n.parent,
                    "tags": sorted(n.tags),
                    "digest": n.digest,
                    "confidence": round(float(n.confidence), 6),
                    "evidence": sorted([e.to_dict() for e in n.evidence],
                                       key=lambda d: d["ref"])}
                   for n in nodes), key=lambda d: d["id"])


def export_bundle(store, meta=None):
    nodes = _canonical(store.all())
    body = {"format": FORMAT, "meta": meta or {}, "nodes": nodes}
    body["hash"] = content_digest(json.dumps(nodes, sort_keys=True,
                                             ensure_ascii=False))
    body["stats"] = store.stats()
    return body


def import_bundle(store, bundle, keep_ids=True):
    if bundle.get("format") != FORMAT:
        raise ValueError("unsupported bundle format: %r" % (bundle.get("format"),))
    added, merged = 0, 0
    # two passes so parents exist before children are linked
    nodes = bundle.get("nodes", [])
    for rec in nodes:
        f = Fact(rec["title"], rec.get("summary", ""), [],
                 None, rec.get("tags"),
                 rec.get("status"), None, rec.get("confidence", 1.0))
        f.digest = rec.get("digest", f.digest)
        if keep_ids and rec.get("id"):
            f.id = rec["id"]
        _, created = store.add(f)
        added += 1 if created else 0
        merged += 0 if created else 1
    return {"imported": added, "merged": merged}


def verify_bundle(bundle):
    if bundle.get("format") != FORMAT:
        return {"ok": False, "reason": "bad-format"}
    nodes = bundle.get("nodes", [])
    expect = content_digest(json.dumps(nodes, sort_keys=True,
                                       ensure_ascii=False))
    ok = expect == bundle.get("hash")
    # structural checks
    ids = set(n["id"] for n in nodes)
    dangling = [n["id"] for n in nodes if n.get("parent")
                and n["parent"] not in ids]
    dupes = len(nodes) - len(set(n.get("digest") for n in nodes))
    return {"ok": ok and not dangling, "hash_match": ok,
            "nodes": len(nodes), "dangling_parents": dangling,
            "duplicate_digests": dupes}
