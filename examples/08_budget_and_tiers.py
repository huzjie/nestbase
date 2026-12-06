"""The escalation ladder, priced. Why retrying a weak model is expensive.

    python examples/08_budget_and_tiers.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nestbase.economy.pricing import PriceBook
from nestbase.economy.router import TierRouter
from nestbase.economy.budget import Budget
from nestbase.economy.ledger import Ledger
from nestbase.core.errors import BudgetExceeded


def main():
    book = PriceBook()
    router = TierRouter(book)

    print("--- one attempt at each rung (6k in / 900 out) ---")
    for row in router.ladder_prices():
        print("  %-9s $%-8.4f %5.1fs  quality=%.2f" % (
            row["tier"], row["usd"], row["seconds"], row["quality"]))

    print("\n--- the retry trap: cost of 3 scout attempts vs 1 general ---")
    scout = book.get("scout").price(6000, 900)
    general = book.get("general").price(6000, 900)
    print("  3 x scout   = $%.4f (and still failing 3 times)" % (3 * scout,))
    print("  1 x general = $%.4f" % (general,))
    print("  ratio: %.1fx cheaper to escalate immediately when the scout is"
          " below the task" % (3 * scout / general,))

    print("\n--- budget: three axes, worst one wins ---")
    b = Budget(now_ms=0)
    b.open("run", tokens=200000, usd=5.0, ms=3600000)
    b.charge("run", 150000, 4.2, now_ms=1800000)
    for scope in b.report(1800000):
        print("  %-6s tokens=%d/%s usd=%.2f/%s binding=%s at %.0f%%" % (
            scope["name"], scope["tokens_used"], scope["tokens_limit"],
            scope["usd_used"], scope["usd_limit"], scope["binding"],
            100 * scope["ratio"]))

    print("\n--- guard refuses work that would break the ceiling ---")
    try:
        b.guard("run", 60000, now_ms=1800000)
        print("  admitted")
    except BudgetExceeded as exc:
        print("  refused:", exc)

    print("\n--- ledger view ---")
    L = Ledger()
    L.charge("s1", "scout", 6000, 900, 0, "triage", "t1")
    L.charge("s1", "general", 6000, 900, 0, "escalated", "t1")
    print("  total $%.4f over %d tokens" % (L.total(), L.tokens()))
    print("  $ per solve (1 solved) = $%.4f" % (L.per_solve(1),))
    print("  tier mix:", L.by_tier())


if __name__ == "__main__":
    main()
