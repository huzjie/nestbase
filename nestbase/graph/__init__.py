"""The fact graph: title -> summary -> evidence.

Design note that matters more than any single line of code here:

A long-horizon multi-agent run accumulates knowledge faster than any single
context window can hold. Flat key-value memory fails in two specific ways:

1. **Poisoning.** One wrong fact, once written, is read by every successor and
   gets quoted as authority. There is no place to record "this was retracted".
2. **Context burn.** Reading everything costs tokens linearly in run length.
   By hour 6 the agent spends its whole budget re-reading hour 1.

The three-tier graph attacks both. Reading is cheap by default (titles only),
depth is paid for on demand (summary, then evidence), and every claim carries
provenance plus a retraction channel so a bad fact can be quarantined without
deleting the trail that explains what went wrong.
"""

from nestbase.graph.node import Fact, Tier, Status, Evidence, Provenance
from nestbase.graph.store import FactStore
from nestbase.graph.index import TitleIndex, recall, select
from nestbase.graph.migrate import export_bundle, import_bundle, verify_bundle
from nestbase.graph.scoring import score_node, rank

__all__ = [
    "Fact", "Tier", "Status", "Evidence", "Provenance",
    "FactStore", "TitleIndex", "recall", "select",
    "export_bundle", "import_bundle", "verify_bundle",
    "score_node", "rank",
]
