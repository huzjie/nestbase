"""The run loop and its stop conditions.

Stop conditions, in order of how often they actually fire in practice:

  1. all items terminal            (the good ending)
  2. window closing / budget spent (the honest ending)
  3. max ticks                     (the safety ending)
  4. no progress for N ticks       (the "everything is blocked" ending)

Condition 4 exists because a fleet can be alive, within budget, and doing
nothing -- every worker healthy, every item blocked. Without an explicit
no-progress detector that run burns to the window limit and reports success.
"""

from nestbase.planner.backlog import ItemState
from nestbase.watchdog.quota import QuotaVerdict


class RunResult(object):
    def __init__(self, fleet):
        self.fleet = fleet
        self.stop_reason = ""
        self.ticks = 0
        self.elapsed_ms = 0
        self.done = 0
        self.abandoned = 0
        self.solved_ids = []
        self.abandoned_ids = []

    def summary(self):
        f = self.fleet
        return {
            "stop": self.stop_reason, "ticks": self.ticks,
            "elapsed_s": round(self.elapsed_ms / 1000.0, 1),
            "done": self.done, "abandoned": self.abandoned,
            "items": len(f.backlog.all()),
            "done_fraction": f.backlog.done_fraction(),
            "tokens": f.ledger.tokens(), "usd": f.ledger.total(),
            "sessions": f.lifecycle.spawn_count,
            "recycled": f.lifecycle.recycle_count,
            "facts": len(f.store),
        }

    def to_dict(self):
        return {"summary": self.summary(), "solved": self.solved_ids,
                "abandoned": self.abandoned_ids}


class Runner(object):
    def __init__(self, fleet, sink=None, verbose=False):
        self.fleet = fleet
        self.fleet.sink = sink or _default_sink(fleet)
        self.sink = self.fleet.sink
        self.verbose = verbose
        self.ticks = 0
        self.no_progress = 0

    def loop(self, max_ticks=400):
        f = self.fleet
        t0 = f.clock.now_ms()
        res = RunResult(f)
        while self.ticks < max_ticks:
            self.ticks += 1
            # 1. reports first: banking before assigning prevents double-spend
            banked = self.sink.drain_reports()
            # 2. liveness
            reaps = f.reaper.sweep("soldier")
            # 3. budget / clock
            verdict = f.quota.admit(f.clock.now_ms(), expected_turns=2)
            if verdict.action == QuotaVerdict.CLOSE:
                res.stop_reason = "window-closing"
                break
            # 4. dispatch
            made = f.dispatcher.tick(role="soldier", max_assign=2)
            # 5. work: fresh assignments, then any held item whose owner is
            #    alive and unsaturated. This is what makes a long run *long*:
            #    workers grind a queue instead of idling after one turn.
            for asg in made:
                self._work(asg)
            self._continue_held()
            # 6. heartbeat all living
            for s in f.lifecycle.living():
                f.monitor.beat(s, f.clock.now_ms())
            # 7. stop tests
            open_items = [i for i in f.backlog.all() if not i.terminal]
            if not open_items:
                res.stop_reason = "complete"
                break
            # "Progress" means capacity to keep working, not only new results.
            # A blocked item is still retryable until stop-loss fires, and a
            # worker with an unfinished item can still make another turn --
            # counting only new assignments here declares no-progress while the
            # board is full of work, which is the worst possible stop.
            workable = [i for i in open_items
                        if i.state in (ItemState.OPEN, ItemState.PARTIAL,
                                       ItemState.BLOCKED)
                        and i.attempts < f.doctrine.max_attempts]
            progressed = bool(made) or bool(banked) or bool(reaps) or bool(workable)
            self.no_progress = 0 if progressed else self.no_progress + 1
            if self.no_progress >= 3:
                res.stop_reason = "no-progress"
                break
            if f.budget.exhausted(f.clock.now_ms()):
                res.stop_reason = "budget"
                break
        if not res.stop_reason:
            res.stop_reason = "max-ticks"
        res.ticks = self.ticks
        res.elapsed_ms = f.clock.now_ms() - t0
        res.solved_ids = [i.id for i in f.backlog.all()
                          if i.state == ItemState.DONE]
        res.abandoned_ids = [i.id for i in f.backlog.all()
                             if i.state == ItemState.ABANDONED]
        res.done = len(res.solved_ids)
        res.abandoned = len(res.abandoned_ids)
        f.events.emit("stop", reason=res.stop_reason, ticks=res.ticks,
                      done=res.done, abandoned=res.abandoned)
        return res

    def _continue_held(self):
        f = self.fleet
        touched = set()
        for item in f.backlog.all():
            if item.terminal or not item.assigned_to:
                continue
            if item.assigned_to in touched:
                continue
            sess = f.lifecycle.sessions.get(item.assigned_to)
            if sess is None or not sess.alive():
                item.release(f.clock.now_ms(), ItemState.PARTIAL)
                continue
            if sess.saturated(f.lifecycle.saturated_ratio):
                continue
            from nestbase.planner.dispatcher import Assignment
            from nestbase.planner.doctrine import Decision
            dec = f.doctrine.judge(item, f.dispatcher._ctx(item,
                                                           f.clock.now_ms()))
            if dec.action == Decision.ABANDON:
                item.abandon(dec.reason, f.clock.now_ms())
                f.events.emit("abandon", item=item.id, reason=dec.reason)
                continue
            if dec.action == Decision.DEFER:
                continue
            touched.add(sess.id)
            self._work(Assignment(item, sess, dec.tier or sess.tier, dec))

    def _work(self, asg):
        """Give one assignment a single turn.

        A turn that produces no new information (a retry of the same failed
        move by the same tier) is not progress; it is why stop-loss exists.
        """
        f = self.fleet
        sess = asg.session
        prompt = _work_prompt(f, asg)
        try:
            turn = f.turn(sess, prompt, {"purpose": "work", "task": asg.item.id},
                          task=asg.item.id)
        except Exception as exc:
            asg.item.release(f.clock.now_ms(), ItemState.PARTIAL)
            f.events.emit("work-error", session=sess.id, item=asg.item.id,
                          error=str(exc)[:160])
            return None
        reply = turn.reply or ""
        if _claims_done(reply):
            self.sink.intake(sess, reply, asg.item.id)
        elif _claims_blocked(reply):
            # A reported blocker is a *result*: bank it, then release the item
            # so a stronger tier can pick it up. Marking it hard-blocked would
            # park it forever, which is how a fleet stalls with budget in hand.
            self.sink.intake(sess, reply, asg.item.id, status="partial")
            asg.item.release(f.clock.now_ms(), ItemState.PARTIAL)
        else:
            asg.item.partial(_condense(reply, 160), f.clock.now_ms())
            asg.item.release(f.clock.now_ms(), ItemState.PARTIAL)
        return turn


def _default_sink(fleet):
    from nestbase.orchestrator.sink import Sink
    return Sink(fleet)


def _work_prompt(fleet, asg):
    from nestbase.graph.index import recall, render
    from nestbase.graph.node import Tier
    nodes, rep = recall(fleet.store, asg.item.title, Tier.SUMMARY,
                        limit=3, index=fleet.index, budget_tokens=600)
    ctx = render(nodes, Tier.SUMMARY,
                 header="## What is already known") if nodes else ""
    ho = asg.session.handover_in
    hop = ho.to_prompt() if ho is not None else ""
    return ("TASK: %s\n\n%s\n%s\n"
            "Report with `STATUS: ok|partial|blocked|no-finding` on the first "
            "line, then one short paragraph of fact. No preamble." % (
                asg.item.title, hop, ctx))


def _claims_done(text):
    t = (text or "").lower()
    return "status: ok" in t or "status: done" in t


def _claims_blocked(text):
    t = (text or "").lower()
    return "status: blocked" in t or "status: no-finding" in t


def _condense(text, n):
    return " ".join((text or "").split())[:n]
