"""Fact node: the unit of knowledge."""

from nestbase.core.ids import short_id
from nestbase.core.hashing import content_digest


class Tier:
    TITLE = "title"
    SUMMARY = "summary"
    EVIDENCE = "evidence"
    ORDER = (TITLE, SUMMARY, EVIDENCE)

    @staticmethod
    def rank(tier):
        try:
            return Tier.ORDER.index(tier)
        except ValueError:
            raise ValueError("unknown tier: %r" % (tier,))


class Status:
    """A node is never deleted, only reclassified.

    RETRACTED exists because the single most expensive multi-agent failure is
    *confident recycling of a wrong fact*. If the only options are keep/delete,
    teams keep it (deletion loses the lesson) and it propagates. Explicit
    retraction with a reason quarantines the fact while keeping the record.
    """

    ACTIVE = "active"
    DISPUTED = "disputed"
    RETRACTED = "retracted"
    SUPERSEDED = "superseded"

    @staticmethod
    def usable(status):
        return status in (Status.ACTIVE, Status.DISPUTED)


class Evidence:
    """A pointer to where a claim came from. Never the artifact itself."""

    __slots__ = ("kind", "ref", "excerpt", "locator")

    KINDS = ("tool-output", "document", "observation", "inference",
             "prior-fact", "human")

    def __init__(self, kind, ref, excerpt="", locator=""):
        if kind not in Evidence.KINDS:
            raise ValueError("unknown evidence kind: %r" % (kind,))
        self.kind = kind
        self.ref = ref
        self.excerpt = excerpt
        self.locator = locator

    def to_dict(self):
        return {"kind": self.kind, "ref": self.ref,
                "excerpt": self.excerpt, "locator": self.locator}

    @classmethod
    def from_dict(cls, d):
        return cls(d.get("kind", "observation"), d.get("ref", ""),
                   d.get("excerpt", ""), d.get("locator", ""))

    def token_cost(self):
        return max(1, (len(self.excerpt) + 3) // 4)


class Provenance:
    """Who asserted it, when, and at what cost. Cheap to store, dear to omit."""

    __slots__ = ("session_id", "role", "tier_source", "ts_ms", "cost_usd")

    def __init__(self, session_id="", role="", tier_source="", ts_ms=0,
                 cost_usd=0.0):
        self.session_id = session_id
        self.role = role
        self.tier_source = tier_source
        self.ts_ms = ts_ms
        self.cost_usd = cost_usd

    def to_dict(self):
        return {"session_id": self.session_id, "role": self.role,
                "tier_source": self.tier_source, "ts_ms": self.ts_ms,
                "cost_usd": round(self.cost_usd, 6)}

    @classmethod
    def from_dict(cls, d):
        return cls(d.get("session_id", ""), d.get("role", ""),
                   d.get("tier_source", ""), d.get("ts_ms", 0),
                   d.get("cost_usd", 0.0))


class Fact:
    """One node in the fact graph."""

    __slots__ = ("id", "title", "summary", "evidence", "parent", "children",
                 "tags", "status", "provenance", "confidence", "revision",
                 "digest", "kind")

    def __init__(self, title, summary="", evidence=None, parent=None, tags=None,
                 status=None, provenance=None, confidence=1.0, kind="fact",
                 node_id=None, revision=1, digest=None):
        if not title or not title.strip():
            raise ValueError("fact title must not be empty")
        self.title = title.strip()
        self.summary = (summary or "").strip()
        self.evidence = list(evidence or [])
        self.parent = parent
        self.children = []
        self.tags = list(tags or [])
        self.status = status or Status.ACTIVE
        self.provenance = provenance or Provenance()
        self.confidence = float(confidence)
        self.kind = kind
        self.revision = int(revision)
        # Identity is the *title*, not title+summary. Two workers describing
        # the same finding in different words must collapse into one node;
        # hashing the summary too makes every rephrasing a new fact, which is
        # exactly the duplication this graph exists to prevent.
        self.digest = digest or content_digest(self.title)
        self.id = node_id or short_id("fact", "%s|%s" % (self.title, self.digest))

    # -- derived -------------------------------------------------------
    @property
    def usable(self):
        return Status.usable(self.status)

    def token_cost(self, tier=Tier.EVIDENCE):
        """Cost of reading this node at a given depth."""
        n = 0
        if Tier.rank(tier) >= 0:
            n += max(1, (len(self.title) + 3) // 4)
        if Tier.rank(tier) >= 1:
            n += max(1, (len(self.summary) + 3) // 4)
        if Tier.rank(tier) >= 2:
            n += sum(e.token_cost() for e in self.evidence) or 1
        return n

    # -- serialisation -------------------------------------------------
    def to_dict(self):
        return {
            "id": self.id, "title": self.title, "summary": self.summary,
            "evidence": [e.to_dict() for e in self.evidence],
            "parent": self.parent, "children": list(self.children),
            "tags": list(self.tags), "status": self.status,
            "provenance": self.provenance.to_dict(),
            "confidence": self.confidence, "revision": self.revision,
            "digest": self.digest, "kind": self.kind,
        }

    @classmethod
    def from_dict(cls, d):
        f = cls(d["title"], d.get("summary", ""),
                [Evidence.from_dict(e) for e in d.get("evidence", [])],
                d.get("parent"), d.get("tags"),
                d.get("status"), Provenance.from_dict(d.get("provenance", {})),
                d.get("confidence", 1.0), d.get("kind", "fact"),
                d.get("id"), d.get("revision", 1), d.get("digest"))
        f.children = list(d.get("children", []))
        return f

    def line(self, tier=Tier.TITLE):
        """One-line rendering for title-tier reads."""
        flag = "" if self.status == Status.ACTIVE else " [%s]" % (self.status,)
        return "- %s%s" % (self.title, flag)

    def render(self, tier=Tier.SUMMARY, width=0):
        """Render at a depth. Evidence is indented and truncated to `width`."""
        parts = []
        if Tier.rank(tier) >= 0:
            parts.append("### %s" % (self.title,))
            meta = []
            if self.status != Status.ACTIVE:
                meta.append(self.status)
            if self.confidence < 1.0:
                meta.append("conf=%.2f" % (self.confidence,))
            if self.tags:
                meta.append(",".join(self.tags[:4]))
            if meta:
                parts.append("_%s_" % (" | ".join(meta),))
        if Tier.rank(tier) >= 1 and self.summary:
            parts.append(self.summary)
        if Tier.rank(tier) >= 2:
            for e in self.evidence:
                ex = e.excerpt
                if width and len(ex) > width:
                    ex = ex[:width] + "..."
                parts.append("  > [%s:%s] %s" % (e.kind, e.ref, ex))
        return "\n".join(parts)

    def __repr__(self):
        return "<Fact %s %r children=%d>" % (
            self.id, self.title[:32], len(self.children))
