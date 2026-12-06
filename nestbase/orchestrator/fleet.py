"""Fleet assembly + the commander loop.

The loop is boring on purpose:

    while items remain and the window is open:
        drain reports  -> bank facts, close items
        reap dead      -> respawn with handover
        recycle full   -> handover, fresh context
        assign work    -> cheapest-first, tier by doctrine
        beat           -> refresh heartbeats

Every step is a call into a part that is tested in isolation. The fleet adds
ordering and the stop conditions and nothing else.
"""

import os

from nestbase.core.clock import Clock
from nestbase.core.paths import Home, ensure_dir
from nestbase.economy.budget import Budget
from nestbase.economy.ledger import Ledger
from nestbase.economy.pricing import PriceBook, DEFAULT_TIERS
from nestbase.economy.router import TierRouter
from nestbase.graph.store import FactStore
from nestbase.graph.index import TitleIndex
from nestbase.bus.journal import Journal
from nestbase.bus.protocol import validate
from nestbase.bus.message import Message, Intent
from nestbase.planner.backlog import Backlog, ItemState
from nestbase.planner.doctrine import Doctrine
from nestbase.planner.dispatcher import Dispatcher
from nestbase.telemetry.events import EventLog
from nestbase.watchdog.heartbeat import HeartbeatMonitor
from nestbase.watchdog.keypool import KeyPool
from nestbase.watchdog.quota import Quota
from nestbase.watchdog.reaper import Reaper, ReapPolicy
from nestbase.worker.lifecycle import Lifecycle
from nestbase.worker.launcher import SimLauncher


class FleetConfig(object):
    def __init__(self, context_limit=260000, saturated_ratio=0.92,
                 max_attempts=3, window_ms=8 * 3600 * 1000,
                 token_budget=None, usd_budget=None, tiers=None,
                 heartbeat_ttl_ms=90000, max_sessions=200,
                 max_ticks=400, seed=20261206):
        self.context_limit = context_limit
        self.saturated_ratio = saturated_ratio
        self.max_attempts = max_attempts
        self.window_ms = window_ms
        self.token_budget = token_budget
        self.usd_budget = usd_budget
        self.tiers = tiers or DEFAULT_TIERS
        self.heartbeat_ttl_ms = heartbeat_ttl_ms
        self.max_sessions = max_sessions
        self.max_ticks = max_ticks
        self.seed = seed

    def to_dict(self):
        return {k: v for k, v in self.__dict__.items() if k != "tiers"}


class Fleet(object):
    """One orchestrated run."""

    def __init__(self, goal, script, home=None, config=None, clock=None,
                 run_id=None, echo=False):
        self.goal = goal
        self.config = config or FleetConfig()
        self.clock = clock or Clock()
        self.run_id = run_id or "run-%s" % (self.clock.now_ms(),)
        self.home = home or Home(os.path.join(".", "artifacts"), self.run_id)
        self.home.ensure()
        self.store = FactStore(self.home.facts_path)
        self.store.home = self.home
        self.index = TitleIndex()
        self.journal = Journal(self.home.journal_path)
        self.events = EventLog(
            os.path.join(self.home.run_dir, "events.jsonl"),
            self.clock, echo=echo)
        self.ledger = Ledger(PriceBook(self.config.tiers))
        self.budget = Budget(self.clock.now_ms())
        self.router = TierRouter(self.ledger.book)
        self.backlog = Backlog()
        self.doctrine = Doctrine(max_attempts=self.config.max_attempts)
        self.monitor = HeartbeatMonitor(ttl_ms=self.config.heartbeat_ttl_ms)
        self.quota = Quota(self.config.window_ms)
        self.keys = KeyPool(["k-%02d" % i for i in range(3)],
                            now_ms=self.clock.now_ms())
        self.launcher = SimLauncher(script, clock=self.clock)
        self.lifecycle = Lifecycle(
            self.launcher, self.store, self.clock,
            context_limit=self.config.context_limit,
            saturated_ratio=self.config.saturated_ratio,
            max_sessions=self.config.max_sessions, journal=self.events)
        self.sink = None
        self.dispatcher = Dispatcher(
            self.backlog, self.doctrine, self.lifecycle, self,
            self.clock, tier_for=self.router.choose, journal=self.events)
        self.reaper = Reaper(self.lifecycle, self.backlog, self.monitor,
                             self.clock, journal=self.events,
                             policy=ReapPolicy.RESPAWN)
        self.budget.open("run", tokens=self.config.token_budget,
                         usd=self.config.usd_budget,
                         ms=self.config.window_ms)
        self.result = None
        self.home.write_meta({"goal": goal, "run_id": self.run_id,
                              "config": self.config.to_dict()})

    # -- economy interface (used by dispatcher via duck typing) ---------
    def solved_count(self):
        return len([i for i in self.backlog.all()
                    if i.state == ItemState.DONE])

    # -- facts ---------------------------------------------------------
    def write_fact(self, session, title, summary, evidence=None, parent=None,
                   tags=None):
        from nestbase.graph.node import Fact, Evidence, Provenance
        evs = [Evidence(*e) if isinstance(e, (list, tuple)) else e
               for e in (evidence or [])]
        fact = Fact(title, summary, evs, parent, tags,
                    provenance=Provenance(session.id if session else "",
                                          session.role if session else "",
                                          "worker", self.clock.now_ms()))
        fact, created = self.store.add(fact)
        self.index.add(fact)
        self.journal.emit(Message(
            session.id if session else "commander",
            session.role if session else "commander", Intent.CLAIM,
            "graph", title, refs=[fact.id],
            payload={"title": title, "summary": summary[:400]}))
        return fact, created

    # -- one turn, fully metered ---------------------------------------
    def turn(self, session, prompt, hint=None, task=""):
        """Send a prompt to a worker, validating and metering the exchange."""
        self.budget.guard("run", (len(prompt) + 3) // 4,
                          self.clock.now_ms())
        turn = self.launcher.send(session, prompt, hint)
        spec = self.ledger.book.get(session.tier)
        entry = self.ledger.charge(session, session.tier, turn.tokens_in,
                                  turn.tokens_out, turn.ts_ms, hint and
                                  hint.get("purpose", "") or "", task)
        self.budget.charge("run", turn.tokens, entry.usd, self.clock.now_ms())
        self.quota.observe(turn.duration_ms)
        self.monitor.beat(session, self.clock.now_ms(), work=True)
        self.events.emit("turn", session=session.id, role=session.role,
                         tier=session.tier, tokens=turn.tokens,
                         usd=round(entry.usd, 6),
                         occupancy=round(session.occupancy, 3),
                         task=task or None)
        return turn

    # -- the loop ------------------------------------------------------
    def run(self, ticks=None, report=True):
        from nestbase.orchestrator.sink import Sink
        from nestbase.orchestrator.runner import Runner
        runner = Runner(self)
        self.result = runner.loop(ticks or self.config.max_ticks)
        if report:
            self.events.emit("run-done", **self.result.summary())
        return self.result

    def snapshot(self):
        from nestbase.telemetry.snapshot import take
        return take(self)

    def __repr__(self):
        return "<Fleet %s items=%d sessions=%d>" % (
            self.run_id, len(self.backlog.all()), self.lifecycle.spawn_count)
