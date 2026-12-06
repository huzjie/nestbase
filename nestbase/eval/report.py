"""Turn a suite result into markdown/csv. Always includes the failures."""


class EvalReport(object):
    def __init__(self, rows, rubric_rows=None):
        self.rows = rows
        self.rubric_rows = rubric_rows or []

    def to_markdown(self):
        cols = ["case", "items", "solved", "verified_solved", "false_rate",
                "abandoned", "usd", "usd_per_verified", "recycled", "stop"]
        L = ["| " + " | ".join(cols) + " |",
             "|" + "|".join("---" for _ in cols) + "|"]
        for r in self.rows:
            L.append("| " + " | ".join(_cell(r.get(c)) for c in cols) + " |")
        if self.rubric_rows:
            L.append("")
            L.append("### Rubric")
            L.append("")
            for rr in self.rubric_rows:
                L.append("- **%s**: %s (%s)" % (
                    rr["case"], "PASS" if rr["passed"] else "FAIL",
                    ", ".join("%s=%s" % (c["check"], c["value"])
                              for c in rr["checks"])))
        return "\n".join(L)

    def to_csv(self):
        if not self.rows:
            return ""
        cols = list(self.rows[0])
        L = [",".join(cols)]
        for r in self.rows:
            L.append(",".join(str(r.get(c, "")).replace(",", ";") for c in cols))
        return "\n".join(L)

    def totals(self):
        n = len(self.rows)
        return {"cases": n,
                "verified": sum(r["verified_solved"] for r in self.rows),
                "false": sum(r["false_success"] for r in self.rows),
                "usd": round(sum(r["usd"] for r in self.rows), 4),
                "abandoned": sum(r["abandoned"] for r in self.rows)}


def _cell(v):
    if isinstance(v, float):
        return "%.4f" % (v,)
    return str(v)
