"""Query-level bookkeeping: what recall actually cost, per question.

Kept separate from `index.py` so the retrieval code stays free of accounting
and the accounting stays testable with fixed numbers.
"""


class RecallLedger:
    """Accumulates recall costs so the run report can show a real ratio."""

    def __init__(self):
        self.rows = []

    def record(self, report, full_scan_tokens=None):
        row = dict(report)
        if full_scan_tokens is None:
            full_scan_tokens = report.get("scan_cost", 0)
        row["full_scan_tokens"] = full_scan_tokens
        row["saved_tokens"] = max(0, full_scan_tokens - report["tokens"])
        row["saved_ratio"] = (
            round(row["saved_tokens"] / float(full_scan_tokens), 4)
            if full_scan_tokens else 0.0)
        self.rows.append(row)
        return row

    def totals(self):
        used = sum(r["tokens"] for r in self.rows)
        full = sum(r["full_scan_tokens"] for r in self.rows)
        return {
            "queries": len(self.rows), "tokens": used,
            "full_tokens": full,
            "saved": full - used,
            "saved_ratio": round((full - used) / float(full), 4) if full else 0.0,
        }

    def summary(self):
        t = self.totals()
        return ("recall: %d queries, %d tokens vs %d for full reads "
                "(saved %.1f%%)" % (t["queries"], t["tokens"],
                                    t["full_tokens"], 100.0 * t["saved_ratio"]))
