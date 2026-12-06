import unittest

from tests.helpers import clock

from nestbase.worker.session import Session, SessionState
from nestbase.worker.handover import Handover, HandoverBuffer, FIELDS
from nestbase.worker.launcher import SimLauncher
from nestbase.worker.lifecycle import Lifecycle, budget_for_turns
from nestbase.graph.store import FactStore
from nestbase.core.errors import SessionLost

GOOD = """1. DONE: found /admin, 200
2. DEAD-ENDS: sqli on login, parameterised
3. NEXT: enumerate /api
4. TRAPS: 403 looks like block
5. REFS: fact_aaa, fact_bbb"""


class TestSession(unittest.TestCase):
    def test_context_saturates(self):
        s = Session("soldier", "soldier", context_limit=100)
        s.state = SessionState.RUNNING
        s.charge_context(96)
        self.assertEqual(s.state, SessionState.SATURATED)
        self.assertTrue(s.saturated(0.95))

    def test_terminal_states_not_alive(self):
        for st in SessionState.TERMINAL:
            s = Session("a", "b")
            s.state = st
            self.assertFalse(s.alive())

    def test_tokens_used_sums_turns(self):
        from nestbase.worker.session import Turn
        s = Session("a", "b")
        s.turns.append(Turn(0, "p", "r", 10, 5))
        s.turns.append(Turn(1, "p", "r", 7, 3))
        self.assertEqual(s.tokens_used, 25)


class TestHandover(unittest.TestCase):
    def test_parse_complete(self):
        s = Session("soldier", "soldier")
        ho = Handover.from_reply(s, GOOD)
        self.assertTrue(ho.is_complete())
        self.assertEqual(ho.ref_ids, ["fact_aaa", "fact_bbb"])
        self.assertIn("sqli", ho.dead_ends)

    def test_parse_partial_marks_unknown(self):
        s = Session("soldier", "soldier")
        ho = Handover.from_reply(s, "1. DONE: only this")
        self.assertFalse(ho.is_complete())
        self.assertIn("next", ho.unknown_fields())

    def test_chinese_labels(self):
        s = Session("soldier", "soldier")
        ho = Handover.from_reply(s, "完成: x\n失败: y\n下一步: z\n坑: t\n引用: none")
        self.assertTrue(ho.done)
        self.assertTrue(ho.traps)

    def test_empty_handover_is_labelled(self):
        s = Session("soldier", "soldier")
        ho = Handover.from_reply(s, "...")
        self.assertEqual(ho.reason, "unparseable")
        self.assertEqual(ho.next, "")

    def test_empty_factory_fills_unknown(self):
        s = Session("a", "b")
        ho = Handover.empty(s, "crash")
        self.assertEqual(ho.done, "UNKNOWN")
        self.assertEqual(ho.reason, "crash")

    def test_prompt_framing(self):
        s = Session("soldier", "soldier")
        p = Handover.from_reply(s, GOOD).to_prompt()
        self.assertIn("DEAD-ENDS (do not retry)", p)

    def test_buffer_keeps_last_n(self):
        b = HandoverBuffer(keep=2)
        s = Session("soldier", "soldier")
        for i in range(4):
            b.add(Handover.from_reply(s, GOOD))
        self.assertEqual(len(b.chain("soldier")), 2)

    def test_buffer_quality(self):
        b = HandoverBuffer()
        s = Session("soldier", "soldier")
        b.add(Handover.from_reply(s, GOOD))
        self.assertEqual(b.quality(), 1.0)


class TestLauncher(unittest.TestCase):
    def test_sim_launcher_counts_tokens(self):
        c = clock()
        l = SimLauncher(lambda s, p, h: {"reply": "hello"}, c)
        s = Session("a", "b")
        l.spawn(s)
        t = l.send(s, "prompt")
        self.assertGreater(t.tokens_in, 0)
        self.assertGreater(t.tokens_out, 0)

    def test_fail_raises_session_lost(self):
        l = SimLauncher(lambda s, p, h: {"fail": "boom"})
        s = Session("a", "b")
        l.spawn(s)
        with self.assertRaises(SessionLost):
            l.send(s, "p")

    def test_subprocess_launcher_unavailable(self):
        from nestbase.worker.launcher import SubprocessLauncher
        l = SubprocessLauncher(["definitely-not-a-binary-xyz"])
        self.assertFalse(l.available())


class TestLifecycle(unittest.TestCase):
    def setUp(self):
        self.c = clock()
        self.store = FactStore()
        self.l = Lifecycle(SimLauncher(self._script, self.c), self.store,
                           self.c, context_limit=200)

    @staticmethod
    def _script(session, prompt, hint):
        if (hint or {}).get("purpose") == "handover":
            return {"reply": GOOD}
        return {"reply": "STATUS: ok\nworked", "saturate_after": 120}

    def test_spawn_registers(self):
        s = self.l.spawn("soldier", "soldier")
        self.assertEqual(len(self.l.living()), 1)
        self.assertEqual(self.l.spawn_count, 1)

    def test_recycle_creates_handover_fact(self):
        s = self.l.spawn("soldier", "soldier")
        self.l.launcher.send(s, "work")
        succ, ho, node = self.l.recycle(s, "next thing")
        self.assertFalse(s.alive())
        self.assertTrue(succ.alive())
        self.assertEqual(s.successor, succ.id)
        self.assertEqual(len([n for n in self.store.all()
                              if n.kind == "handover"]), 1)
        self.assertEqual(self.l.recycle_count, 1)

    def test_successor_inherits_handover(self):
        s = self.l.spawn("soldier", "soldier")
        succ, ho, _ = self.l.recycle(s)
        self.assertIsNotNone(succ.handover_in)
        self.assertIn("/admin", succ.handover_in.done)
        self.assertIn("DONE", succ.handover_in.to_prompt())

    def test_max_sessions_enforced(self):
        l = Lifecycle(SimLauncher(self._script), FactStore(), self.c,
                      max_sessions=1)
        l.spawn("a", "b")
        with self.assertRaises(SessionLost):
            l.spawn("a", "b")

    def test_budget_for_turns(self):
        self.assertEqual(budget_for_turns(0, 1000, 5000), 5)
        self.assertEqual(budget_for_turns(10, 1000, 5000), 0)


if __name__ == "__main__":
    unittest.main()
