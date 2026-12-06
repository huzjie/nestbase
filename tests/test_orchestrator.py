import json
import os
import unittest

from tests.helpers import tmp_home

from nestbase import driver
from nestbase.orchestrator.fleet import FleetConfig
from nestbase.scenario.script import WorkerProfile, Script
from nestbase.scenario.events import FailureInjector, FaultyScript
from nestbase.telemetry.events import EventLog
from nestbase.telemetry.timeline import Timeline
from nestbase.telemetry.snapshot import take
from nestbase.watchdog.heartbeat import HeartbeatMonitor
from nestbase.watchdog.keypool import KeyPool, KeyState
from nestbase.watchdog.quota import Quota, QuotaVerdict
from nestbase.eval.suite import Suite, Case
from nestbase.eval.rubric import Rubric
from nestbase.orchestrator.report import build_report


class TestRun(unittest.TestCase):
    def test_run_completes_board(self):
        """Not every item must be DONE -- stop-loss abandon is a legitimate
        outcome. What must hold: the run terminates cleanly, most items are
        verified, and every unfinished item says why."""
        f, r = driver.run("recon", ticks=300, root=tmp_home())
        self.assertIn(r.summary()["stop"], ("complete", "no-progress"))
        self.assertGreaterEqual(f.backlog.done_fraction(), 0.75)
        for item in f.backlog.all():
            if item.state != "done":
                self.assertTrue(item.abandon_reason or item.notes,
                                "%s unfinished without a reason" % item.title)

    def test_deterministic_across_runs(self):
        f1, r1 = driver.run("recon", ticks=300, root=tmp_home(), seed=99)
        f2, r2 = driver.run("recon", ticks=300, root=tmp_home(), seed=99)
        self.assertEqual(r1.summary()["facts"], r2.summary()["facts"])
        self.assertEqual(r1.summary()["tokens"], r2.summary()["tokens"])

    def test_artifacts_written(self):
        f, r = driver.run("research", ticks=100, root=tmp_home())
        paths = driver.artifacts(f, r)
        for k in ("report", "snapshot", "ledger"):
            self.assertTrue(os.path.exists(paths[k]))

    def test_graph_rooted_at_goal(self):
        f, _ = driver.run("recon", ticks=30, root=tmp_home())
        self.assertTrue(any(n.title.startswith("goal:") for n in f.store.all()))

    def test_crash_injection_still_completes(self):
        f, r = driver.run("flaky", ticks=400, root=tmp_home(),
                          faults={"rate": 0.3})
        self.assertGreater(f.reaper.stats()["reaped"], 0)
        self.assertGreater(f.backlog.done_fraction(), 0.5)

    def test_score_reports_false_success(self):
        f, r = driver.run("recon", ticks=300, root=tmp_home(),
                          profile=WorkerProfile(honesty=0.1))
        sc = driver.score(f, r)
        self.assertIn("false_rate", sc)
        self.assertGreaterEqual(sc["false_rate"], 0)

    def test_low_context_triggers_recycle(self):
        f, r = driver.run("recon", ticks=400, root=tmp_home(),
                          config=FleetConfig(context_limit=7000))
        self.assertGreater(f.lifecycle.recycle_count, 0)


class TestReport(unittest.TestCase):
    def test_report_has_honesty_sections(self):
        f, r = driver.run("recon", ticks=300, root=tmp_home(),
                          profile=WorkerProfile(skill=0.2))
        md = build_report(f, r)
        self.assertIn("What happened", md)
        self.assertIn("What it cost", md)
        self.assertIn("What it learned", md)
        self.assertIn("What kept it up", md)


class TestTelemetry(unittest.TestCase):
    def test_event_log_persist(self):
        d = tmp_home()
        p = os.path.join(d, "e.jsonl")
        log = EventLog(p)
        log.emit("tick", n=1)
        log.emit("tick", n=2)
        self.assertEqual(log.kinds()["tick"], 2)
        log2 = EventLog(p).load()
        self.assertEqual(len(log2), 2)

    def test_timeline_marks(self):
        d = tmp_home()
        log = EventLog(os.path.join(d, "e.jsonl"))
        log.emit("spawn", session="a")
        log.emit("recycle", session="a")
        tl = Timeline(log.events)
        self.assertIn("spawn", tl.marks(["spawn", "recycle"]))

    def test_snapshot_roundtrip(self):
        f, _ = driver.run("recon", ticks=20, root=tmp_home())
        snap = take(f)
        data = json.loads(snap.to_json())
        self.assertIn("board", data["sections"])
        self.assertIn("[board]", snap.to_text())


class TestWatchdog(unittest.TestCase):
    def test_stale_detected(self):
        from nestbase.worker.session import Session
        m = HeartbeatMonitor(ttl_ms=1000)
        s = Session("a", "b")
        m.beat(s, 0)
        self.assertEqual(m.check(s, 5000)[0], "stale")

    def test_idle_is_not_stuck(self):
        from nestbase.worker.session import Session
        m = HeartbeatMonitor(ttl_ms=10000, stuck_turns=3)
        s = Session("a", "b")
        for t in (0, 100, 200, 300):
            m.beat(s, t)
        self.assertEqual(m.check(s, 350)[0], "alive")

    def test_stuck_after_work_beats(self):
        from nestbase.worker.session import Session
        m = HeartbeatMonitor(ttl_ms=10000, stuck_turns=3, stuck_grace_beats=1)
        s = Session("a", "b")
        for t in (0, 100, 200, 300):
            m.beat(s, t, work=True)
        self.assertEqual(m.check(s, 350)[0], "stuck")

    def test_keypool_rotation(self):
        kp = KeyPool(["a", "b"], cooldown_ms=1000)
        k1 = kp.acquire(0)
        kp.penalise(k1["id"], 0, 429)
        k2 = kp.acquire(0)
        self.assertNotEqual(k1["id"], k2["id"])
        self.assertEqual(kp.acquire(1000)["state"], KeyState.READY)

    def test_keypool_auth_failure_kills(self):
        kp = KeyPool(["a"])
        kp.penalise("key0", 0, 401)
        self.assertIsNone(kp.acquire(0))

    def test_keypool_redacts(self):
        kp = KeyPool(["supersecretkey"])
        self.assertNotIn("supersecretkey", str(kp.redacted()))

    def test_quota_closes_near_deadline(self):
        q = Quota(100000, reserve_ms=10000, deadline_ms=5000)
        self.assertEqual(q.admit(0).action, QuotaVerdict.CLOSE)

    def test_quota_defers_when_too_slow(self):
        q = Quota(100000, reserve_ms=1000, deadline_ms=100000)
        for _ in range(3):
            q.observe(40000)
        self.assertEqual(q.admit(0, expected_turns=5).action, QuotaVerdict.DEFER)

    def test_quota_admits_when_ample(self):
        q = Quota(100000, reserve_ms=1000, deadline_ms=100000)
        self.assertEqual(q.admit(0).action, QuotaVerdict.ADMIT)


class TestEval(unittest.TestCase):
    def test_suite_runs_all_cases(self):
        s = Suite("t")
        s.add(Case("recon", pack="recon", ticks=200, root=tmp_home()))
        rows = s.run()
        self.assertEqual(len(rows), 1)
        self.assertIn("verified_solved", rows[0])

    def test_rubric_produces_checks(self):
        f, r = driver.run("recon", ticks=300, root=tmp_home())
        g = Rubric().grade(f, r)
        self.assertIn("checks", g)
        self.assertGreaterEqual(len(g["checks"]), 4)


class TestScenario(unittest.TestCase):
    def test_script_is_deterministic(self):
        from nestbase.worker.session import Session
        s = Script("recon", seed=5)
        sess = Session("soldier", "soldier", context_limit=10 ** 7)
        sess.tier = "soldier"
        a = s(sess, "TASK: top-1000 ports on 10.20.0.11", {"task": "t"})
        b = s(sess, "TASK: top-1000 ports on 10.20.0.11", {"task": "t"})
        self.assertEqual(a["reply"], b["reply"])

    def test_handover_reply_parses(self):
        from nestbase.worker.handover import Handover
        from nestbase.worker.session import Session
        s = Script("recon")
        sess = Session("soldier", "soldier")
        out = s(sess, "You are being recycled", {"purpose": "handover"})
        ho = Handover.from_reply(sess, out["reply"])
        self.assertGreaterEqual(len(HANDOVER_FIELDS) - len(ho.unknown_fields()), 3)

    def test_faulty_script_injects(self):
        from nestbase.worker.session import Session
        s = Script("recon")
        inj = FailureInjector(kinds=["crash"], rate=1.0, seed=1)
        fs = FaultyScript(s, inj)
        sess = Session("a", "b")
        out = fs(sess, "TASK: x", {"task": "t"})
        self.assertIn("fail", out)


HANDOVER_FIELDS = ("done", "dead_ends", "next", "traps", "refs")


if __name__ == "__main__":
    unittest.main()
