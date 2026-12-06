import unittest

from tests.helpers import clock

from nestbase.planner.backlog import Backlog, WorkItem, ItemState
from nestbase.planner.priority import score_item, order, urgency
from nestbase.planner.doctrine import Doctrine, Decision
from nestbase.planner.dispatcher import Dispatcher
from nestbase.economy.pricing import PriceBook, TierSpec, DEFAULT_TIERS
from nestbase.economy.ledger import Ledger
from nestbase.economy.budget import Budget
from nestbase.economy.router import TierRouter
from nestbase.core.errors import BudgetExceeded


class TestBacklog(unittest.TestCase):
    def test_add_and_state(self):
        b = Backlog()
        i = b.add("task one", difficulty=0.4)
        self.assertEqual(i.state, ItemState.OPEN)
        self.assertTrue(i.open)

    def test_claim_increments_attempts(self):
        i = WorkItem("t")
        i.claim("s1", 0)
        self.assertEqual(i.attempts, 1)

    def test_succession_does_not_count_as_attempt(self):
        """The bug this pins: a successor continuing the same attempt must not
        burn a stop-loss credit, or recycling abandons live work."""
        i = WorkItem("t")
        i.claim("s1", 0)
        i.claim("s2", 0, new_attempt=False)
        self.assertEqual(i.attempts, 1)

    def test_bank_done_and_partial(self):
        i = WorkItem("t")
        i.bank("f1", 0)
        self.assertEqual(i.state, ItemState.DONE)
        j = WorkItem("u")
        j.partial("f2", 0)
        self.assertEqual(j.state, ItemState.PARTIAL)
        self.assertEqual(len(j.findings), 1)

    def test_abandon_records_reason(self):
        i = WorkItem("t")
        i.abandon("stop-loss", 5)
        self.assertTrue(i.terminal)
        self.assertEqual(i.abandon_reason, "stop-loss")

    def test_stats(self):
        b = Backlog()
        b.add("a")
        b.add("b")
        b.get(b.all()[0].id).bank("f", 0)
        st = b.stats()
        self.assertEqual(st["items"], 2)
        self.assertEqual(st["done_fraction"], 0.5)

    def test_value_captured(self):
        b = Backlog()
        a = b.add("a", value=2.0)
        b.add("b", value=1.0)
        a.bank("f", 0)
        self.assertAlmostEqual(b.value_captured()["value_ratio"], 0.6667, 3)


class TestPriority(unittest.TestCase):
    def test_easy_scores_above_hard_at_equal_value(self):
        easy = WorkItem("e", difficulty=0.1)
        hard = WorkItem("h", difficulty=0.95)
        self.assertGreater(score_item(easy, 0), score_item(hard, 0))

    def test_failures_lower_score(self):
        a = WorkItem("a")
        b = WorkItem("b")
        b.attempts = 2
        self.assertGreater(score_item(a, 0), score_item(b, 0))

    def test_urgency_ramps(self):
        i = WorkItem("i", deadline_ms=100000)
        self.assertAlmostEqual(urgency(i, 100000 - 3600000), 0.0)
        self.assertEqual(urgency(i, 200000), 1.0)

    def test_order_stable(self):
        items = [WorkItem("a", difficulty=0.5), WorkItem("b", difficulty=0.2)]
        self.assertEqual(order(items, 0)[0].title, "b")


class TestDoctrine(unittest.TestCase):
    def test_stop_loss(self):
        d = Doctrine(max_attempts=2)
        i = WorkItem("t")
        i.attempts = 2
        self.assertEqual(d.judge(i, {}).action, Decision.ABANDON)

    def test_hard_goes_to_top_tier(self):
        d = Doctrine()
        i = WorkItem("t", difficulty=0.9)
        dec = d.judge(i, {"tier_for": lambda it, n: "general"})
        self.assertEqual(dec.action, Decision.ESCALATE)
        self.assertEqual(dec.tier, "general")

    def test_cheap_item_dispatches(self):
        d = Doctrine()
        i = WorkItem("t", difficulty=0.2)
        dec = d.judge(i, {"tier_for": lambda it, n: "scout"})
        self.assertEqual(dec.action, Decision.DISPATCH)

    def test_budget_tail_defers_expensive(self):
        d = Doctrine(abort_if_budget_ratio=0.8)
        i = WorkItem("t", difficulty=0.9)
        dec = d.judge(i, {"budget_ratio": 0.9})
        self.assertEqual(dec.action, Decision.DEFER)

    def test_rescue_banks_partial_near_deadline(self):
        d = Doctrine(rescue_window_ms=60000)
        i = WorkItem("t", difficulty=0.9)
        i.findings.append("f")
        dec = d.judge(i, {"deadline_left_ms": 1000})
        self.assertEqual(dec.action, Decision.RESCUE)

    def test_terminal_deferred(self):
        i = WorkItem("t")
        i.abandon("x", 0)
        self.assertEqual(Doctrine().judge(i, {}).action, Decision.DEFER)

    def test_counters(self):
        d = Doctrine()
        d.judge(WorkItem("t"), {})
        self.assertEqual(d.counters()["dispatch"], 1)

    def test_reference_rules_documented(self):
        self.assertGreaterEqual(len(Doctrine.reference_rules()), 4)


class TestEconomy(unittest.TestCase):
    def test_price_math(self):
        t = TierSpec("x", 1.0, 3.0, 1000)
        self.assertAlmostEqual(t.price(1_000_000, 1_000_000), 4.0)

    def test_ladder_ordering(self):
        names = [t.name for t in PriceBook().ladder()]
        self.assertEqual(names[0], "scout")
        self.assertEqual(names[-1], "general")

    def test_ledger_totals(self):
        L = Ledger()
        L.charge("s1", "soldier", 1_000_000, 0, 0)
        self.assertAlmostEqual(L.total(), 1.0)

    def test_per_solve(self):
        L = Ledger()
        L.charge("s", "soldier", 1_000_000, 0)
        self.assertAlmostEqual(L.per_solve(2), 0.5)

    def test_by_tier_share(self):
        L = Ledger()
        L.charge("s", "scout", 1_000_000, 0)
        L.charge("s", "general", 1_000_000, 0)
        self.assertAlmostEqual(L.share_of_tier("general"),
                               8.0 / 8.15, places=3)

    def test_budget_guard_raises(self):
        b = Budget()
        b.open("run", tokens=100)
        b.charge("run", 90)
        with self.assertRaises(BudgetExceeded):
            b.guard("run", 20)

    def test_budget_binding_axis(self):
        b = Budget(now_ms=0)
        b.open("run", tokens=100, usd=1.0)
        b.charge("run", 5, 0.9)
        self.assertEqual(b.get("run").binding(0)[0], "usd")

    def test_budget_exhausted(self):
        b = Budget()
        b.open("run", tokens=10)
        b.charge("run", 10)
        self.assertTrue(b.exhausted())

    def test_router_escalates_by_attempt(self):
        r = TierRouter(PriceBook())
        i = WorkItem("t", difficulty=0.4)
        self.assertEqual(r.choose(i, 0), "soldier")
        self.assertEqual(r.choose(i, 2), "general")

    def test_router_hard_goes_top(self):
        r = TierRouter(PriceBook())
        self.assertEqual(r.choose(WorkItem("t", difficulty=0.9)), "general")

    def test_ladder_prices_monotone(self):
        rows = TierRouter(PriceBook()).ladder_prices()
        self.assertLess(rows[0]["usd"], rows[-1]["usd"])


class TestDispatcher(unittest.TestCase):
    def _mk(self, limit=1000000):
        from nestbase.worker.lifecycle import Lifecycle
        from nestbase.worker.launcher import SimLauncher
        c = clock()
        b = Backlog()
        life = Lifecycle(SimLauncher(lambda s, p, h: {"reply": "ok"}, c),
                         None, c, context_limit=limit)
        eco = type("E", (), {"budget": Budget()})()
        eco.budget.open("run", tokens=10 ** 9)
        d = Dispatcher(b, Doctrine(), life, eco, c,
                       tier_for=lambda it, n: "soldier")
        return b, d

    def test_assign_one_per_session(self):
        b, d = self._mk()
        for i in range(5):
            b.add("t%d" % i, difficulty=0.2)
        made = d.tick(max_assign=3)
        self.assertLessEqual(len(set(a.session.id for a in made)), len(made))
        self.assertLessEqual(len(made), 3)

    def test_stop_loss_releases_busy_fleet(self):
        b, d = self._mk()
        item = b.add("hard", difficulty=0.2)
        made = d.tick()
        item.attempts = 3
        d.tick()
        self.assertEqual(item.state, ItemState.ABANDONED)


if __name__ == "__main__":
    unittest.main()
