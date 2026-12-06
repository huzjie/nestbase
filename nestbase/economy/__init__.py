"""Cost accounting.

The claim worth defending: in a fleet, *cost per solved unit* is the only
honest number. Raw token spend rewards doing less; raw accuracy rewards
spending more. Every fleet that optimises one in isolation drifts -- usually
toward a very expensive 90% or a very cheap 40%, and both feel like progress
until someone divides.

So: a ledger that prices every turn per tier, a budget that can refuse work,
and a report that always prints solved-per-dollar next to solved-per-task.
"""

from nestbase.economy.pricing import TierSpec, PriceBook, DEFAULT_TIERS
from nestbase.economy.ledger import Ledger, Entry
from nestbase.economy.budget import Budget, BudgetScope
from nestbase.economy.router import TierRouter

__all__ = ["TierSpec", "PriceBook", "DEFAULT_TIERS", "Ledger", "Entry",
           "Budget", "BudgetScope", "TierRouter"]
