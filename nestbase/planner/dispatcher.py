"""The dispatch loop.

Ordering of operations inside one tick matters and is not obvious:

  1. reap what doctrine says is dead (stop-loss) -- otherwise the board fills
     with zombies that keep scoring as "open"
  2. drain reports (a finished worker's result must be banked before the next
     assignment, or its item looks unstarted and gets re-assigned)
  3. recycle saturated workers (frees capacity with a handover first)
  4. assign unclaimed work, cheapest-first, tier chosen by doctrine

If you assign before draining, you double-spend on the same item. That bug
reproduces reliably and costs a whole run; it is why the order is written down
here rather than left to whoever edits the loop next.
"""

from nestbase.core.errors import SessionLost
from nestbase.planner.backlog import ItemState
from nestbase.planner.priority import order as order_items
from nestbase.planner.doctrine import Decision


class Assignment(object):
    __slots__ = ("item", "session", "tier", "decision")

    def __init__(self, item, session, tier, decision):
        self.item = item
        self.session = session
        self.tier = tier
        self.decision = decision

    def __repr__(self):
        return "<Assignment %s -> %s tier=%s>" % (
            self.item.id, self.session.id, self.tier)


class Dispatcher(object):
    def __init__(self, backlog, doctrine, lifecycle, economy, clock,
                 tier_for=None, journal=None, sink=None):
        self.backlog = backlog
        self.doctrine = doctrine
        self.lifecycle = lifecycle
        self.economy = economy
        self.clock = clock
        self.tier_for = tier_for or (lambda item, n: "soldier")
        self.journal = journal
        self.sink = sink
        self.assignments = []
        self.ticks = 0

    # -- main loop ------------------------------------------------------
    def tick(self, role="soldier", max_assign=1, deadline_ms=None):
        """One scheduling pass. Returns the assignments made."""
        now = self.clock.now_ms()
        self.ticks += 1
        made = []

        # 1. stop-loss reaping
        for item in list(self.backlog.all()):
            if item.terminal:
                continue
            dec = self.doctrine.judge(item, self._ctx(item, now))
            if dec.action == Decision.ABANDON:
                item.abandon(dec.reason, now)
                self._emit("abandon", item, dec.reason)
                self._stop_loss(item, role, now)

        # 2. bank reports (via the sink if the caller wired one)
        if self.sink is not None:
            self.sink.drain_reports()

        # 3. recycle saturated workers
        for s in self.lifecycle.living(role):
            if s.saturated(self.lifecycle.saturated_ratio):
                held = self.backlog.claimed_by(s.id)
                nxt = held[0].title if held else ""
                succ, ho, node = self.lifecycle.recycle(s, nxt)
                for it in held:
                    it.release(now, ItemState.PARTIAL)
                    it.claim(succ.id, now, new_attempt=False)
                self._emit("recycle", None,
                           "%s -> %s" % (s.id, succ.id))

        # 4. assign
        if max_assign > 0:
            made = self._assign(role, now, max_assign, deadline_ms)
        return made

    def _assign(self, role, now, count, deadline_ms):
        """Pick work for one tick.

        Items already owned by a living session that has not yet saturate are
        NOT candidates: ownership means "this worker is on it". Items owned by
        a dead session are released back to the pool, which is what makes the
        reaper's successor inherit work rather than orphan it.
        """
        candidates = []
        for item in self.backlog.unclaimed():
            dec = self.doctrine.judge(item, self._ctx(item, now))
            if dec.action in (Decision.DISPATCH, Decision.ESCALATE):
                candidates.append((item, dec))
        candidates.sort(key=lambda pair: (
            -_score(pair[0], now), pair[0].id))
        out = []
        for item, dec in candidates:
            if len(out) >= count:
                break
            sess = self._pick_session(role, dec, now)
            if sess is None:
                sess = self._spawn_for(role, dec, item)
            if sess is None:
                continue
            # one item per session per tick: a worker that already holds work
            # is not idle, and assigning twice forks ownership of the item
            item.claim(sess.id, now)
            asg = Assignment(item, sess, dec.tier, dec)
            self.assignments.append(asg)
            out.append(asg)
            self._emit("assign", item, "%s tier=%s (%s)" % (
                sess.id, dec.tier, dec.reason))
        return out

    # -- helpers --------------------------------------------------------
    def _stop_loss(self, item, role, now):
        """Release the fleet's hold on an abandoned item.

        Two cases, and conflating them was a real bug:

        * the owner is saturated -> it will be recycled this tick anyway; just
          detach the item so it is not carried into the successor, and let the
          recycle proceed (killing a saturated worker here also destroys the
          handover it was about to write).
        * the owner is healthy -> it is stuck on a dead end, so kill it and let
          the reaper spawn a clean successor.
        """
        for sess in self.lifecycle.living(role):
            held = self.backlog.claimed_by(sess.id)
            if item not in held:
                continue
            if sess.saturated(self.lifecycle.saturated_ratio):
                item.assigned_to = None
                continue
            self.lifecycle.kill(sess, "stop-loss")

    def _ctx(self, item, now):
        ratio = 0.0
        if self.economy is not None:
            ratio = self.economy.budget.ratio("run")
        left = None
        if item.deadline_ms:
            left = max(0, item.deadline_ms - now)
        return {"now_ms": now, "budget_ratio": ratio, "tier_for": self.tier_for,
                "deadline_left_ms": left}

    def _pick_session(self, role, dec, now):
        idle = []
        for s in self.lifecycle.living(role):
            if s.tier != dec.tier or not s.alive():
                continue
            if self.backlog.claimed_by(s.id):
                continue
            if s.saturated(self.lifecycle.saturated_ratio):
                continue
            idle.append(s)
        if not idle:
            return None
        busy = set(a.session.id for a in self.assignments
                   if not a.item.terminal)
        idle = [s for s in idle if s.id not in busy]
        if not idle:
            return None
        # longest-idle first: keeps successor chains short
        idle.sort(key=lambda s: (s.turns[0].ts_ms if s.turns else s.born_ms))
        return idle[0]

    def _spawn_for(self, role, dec, item):
        busy = set(a.session.id for a in self.assignments
                   if not a.item.terminal)
        living_same_tier = [s for s in self.lifecycle.living(role)
                            if s.tier == dec.tier and s.id not in busy
                            and not s.saturated(self.lifecycle.saturated_ratio)]
        if living_same_tier:
            return living_same_tier[0]
        try:
            return self.lifecycle.spawn(role, dec.tier,
                                        meta={"opened_for": item.id})
        except SessionLost:
            return None

    def _emit(self, kind, item, text):
        if self.journal is not None:
            self.journal.emit("dispatch", kind=kind,
                              item=item.id if item else None, text=text)

    def stats(self):
        return {"ticks": self.ticks, "assignments": len(self.assignments),
                "doctrine": self.doctrine.counters(),
                "backlog": self.backlog.stats()}


def _score(item, now):
    from nestbase.planner.priority import score_item
    return score_item(item, now)
