"""Reaping dead workers.

The contract, and it is non-negotiable: **the reaper always leaves a successor
with the dead worker's handover, and always gives back its work items**. A
reaper that only kills converts one failure into two.

Reap policies differ by cause:

  crash    -> respawn immediately, same tier; predecessor's cursor inherited
  stuck    -> kill, respawn with an explicit "you were looped" hint
  quota    -> do not respawn; mark items blocked so the commander can choose
"""

from nestbase.core.errors import SessionLost
from nestbase.planner.backlog import ItemState
from nestbase.worker.handover import Handover


class ReapPolicy(object):
    RESPAWN = "respawn"
    KILL_ONLY = "kill-only"
    BLOCK_WORK = "block-work"

    ALL = (RESPAWN, KILL_ONLY, BLOCK_WORK)


class Reaper(object):
    def __init__(self, lifecycle, backlog, monitor, clock, journal=None,
                 policy=ReapPolicy.RESPAWN, max_reaps=64):
        self.lifecycle = lifecycle
        self.backlog = backlog
        self.monitor = monitor
        self.clock = clock
        self.journal = journal
        self.policy = policy
        self.max_reaps = max_reaps
        self.reaped = []       # [(session_id, cause, successor_id)]

    def sweep(self, role=None):
        """Reap both silent-live workers and already-dead ones with no heir.

        A worker whose turn raised (crash injection, killed process) is marked
        DEAD by the launcher, which removes it from `living()` -- so a reaper
        that only scans living workers silently loses every crashed worker's
        items. That bug is invisible until you check `items_lost`.
        """
        now = self.clock.now_ms()
        out = []
        for sess in list(self.lifecycle.sessions.values()):
            if role and sess.role != role:
                continue
            if len(self.reaped) >= self.max_reaps:
                break
            if not sess.alive():
                if sess.successor or sess.state == "done":
                    continue
                out.append(self._reap(sess, "crashed", "dead without successor",
                                      now))
                continue
            verdict, detail = self.monitor.check(sess, now)
            if verdict in ("alive", "unknown"):
                continue
            out.append(self._reap(sess, verdict, detail, now))
        return out

    def _reap(self, sess, cause, detail, now):
        held = self.backlog.claimed_by(sess.id)
        # best effort handover: a dead worker cannot answer, so fall back to
        # what the graph already knows about its assignment
        try:
            ho = self.lifecycle.extract_handover(sess, next_action=(
                held[0].title if held else ""))
        except SessionLost:
            ho = Handover.empty(sess, reason=cause)
            ho.traps = "worker died (%s): %s" % (cause, detail)
        node = self.lifecycle.persist_handover(ho, sess)
        self.lifecycle.kill(sess, cause)
        succ = None
        if self.policy == ReapPolicy.RESPAWN:
            succ, _, _ = self.lifecycle.recycle(sess, held[0].title if held else "")
            for it in held:
                it.release(now, ItemState.PARTIAL)
                # a crash-respawn is a continuation, not a new attempt: the
                # work in flight did not fail, the process did
                it.claim(succ.id, now, new_attempt=(cause != "stale"))
        elif self.policy == ReapPolicy.BLOCK_WORK:
            for it in held:
                it.block("worker reaped: %s" % (cause,), now)
        self.reaped.append((sess.id, cause, succ.id if succ else None))
        if self.journal is not None:
            self.journal.emit("reap", session=sess.id, cause=cause,
                              detail=detail, successor=succ.id if succ else None)
        return {"session": sess.id, "cause": cause, "detail": detail,
                "successor": succ.id if succ else None,
                "handover": node.id, "items": [i.id for i in held]}

    def stats(self):
        by_cause = {}
        for _, cause, _ in self.reaped:
            by_cause[cause] = by_cause.get(cause, 0) + 1
        return {"reaped": len(self.reaped), "by_cause": by_cause,
                "policy": self.policy}
