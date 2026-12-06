"""Spawning, recycling and succession.

The rule that makes a fleet survive an 8-hour run:

    never kill a worker without first extracting its handover.

A worker near context saturation is worth more than a fresh one -- it holds
the local lessons (which approach failed, which flag was already tried) that a
newcomer would rediscover at full price. So `recycle()` always:

   1. asks the saturated worker for a handover (a short, structured note);
   2. writes that note into the fact graph as a `handover` node;
   3. spawns a successor with the same role, pointed at that node;
   4. marks the predecessor dead and records the succession edge.

If step 1 fails (worker already crashed), we still spawn a successor -- it just
inherits only the graph. Degraded succession beats no succession.
"""

from nestbase.core.errors import SessionLost
from nestbase.graph.node import Fact, Evidence, Provenance, Status
from nestbase.worker.session import Session, SessionState
from nestbase.worker.handover import Handover

HANDOVER_PROMPT = """You are being recycled: your context window is full.
Write a handover for your successor. Be brutally specific and short.

Answer these five lines only:
1. DONE: what is finished and verified (with the command or ref that proves it)
2. DEAD-ENDS: what was tried and failed, and why it must not be retried
3. NEXT: the single highest-value next action
4. TRAPS: the one thing that looks right but is wrong
5. REFS: fact ids worth reading (comma separated, or 'none')

Rules: no prose, no restating the task, no encouragement. If you do not know
something, write UNKNOWN -- a successor can act on UNKNOWN, it cannot act on a
confident lie."""


def budget_for_turns(turns, median_tokens, limit):
    """Estimate how many turns remain before saturation.

    used as a planning signal ("this worker has ~14 turns left"), not a
    hard gate -- real CLIs do not expose exact occupancy, so this uses the
    running median which is far more stable than the last value.
    """
    if median_tokens <= 0:
        return 0
    return max(0, int((limit - turns * median_tokens) / median_tokens))


class Lifecycle(object):
    """Owns spawn / recycle / kill for one run."""

    def __init__(self, launcher, store, clock, context_limit=260000,
                 saturated_ratio=0.95, max_sessions=200, journal=None):
        self.launcher = launcher
        self.store = store
        self.clock = clock
        self.context_limit = int(context_limit)
        self.saturated_ratio = saturated_ratio
        self.max_sessions = max_sessions
        self.journal = journal
        self.sessions = {}
        self.succeeded = []      # (predecessor_id, successor_id)
        self.spawn_count = 0
        self.recycle_count = 0

    # -- spawn ---------------------------------------------------------
    def spawn(self, role, tier, meta=None, handover=None, parent=None):
        if self.spawn_count >= self.max_sessions:
            raise SessionLost("-", "max_sessions reached (%d)" % self.max_sessions)
        self._ordinal = getattr(self, "_ordinal", 0) + 1
        sess = Session(role, tier, parent=parent,
                       born_ms=self.clock.now_ms(),
                       context_limit=self.context_limit,
                       meta=meta, home=getattr(self.store, "home", None),
                       ordinal=self._ordinal)
        sess.handover_in = handover
        self.launcher.spawn(sess)
        self.sessions[sess.id] = sess
        self.spawn_count += 1
        if self.journal is not None:
            self.journal.emit("spawn", session=sess.id, role=role, tier=tier,
                              parent=parent,
                              handover=handover.id if handover else None)
        if handover is not None:
            sess.write_log("[lifecycle] inherited handover %s" % handover.id)
            sess.charge_context(handover.token_cost())
        return sess

    # -- ask for a handover --------------------------------------------
    def extract_handover(self, session, next_action=""):
        try:
            turn = self.launcher.send(session, HANDOVER_PROMPT,
                                      hint={"purpose": "handover"})
        except SessionLost as exc:
            return Handover.empty(session, reason="worker lost: %s" % (exc.reason,))
        return Handover.from_reply(session, turn.reply, next_action=next_action)

    # -- recycle -------------------------------------------------------
    def recycle(self, session, next_action=""):
        """Saturated -> handover -> successor. Returns the successor session."""
        ho = self.extract_handover(session, next_action)
        node = self.persist_handover(ho, session)
        self.launcher.kill(session)
        session.state = SessionState.DEAD
        session.died_ms = self.clock.now_ms()
        self.recycle_count += 1
        succ = self.spawn(session.role, session.tier,
                          meta=dict(session.meta, successor_of=session.id),
                          handover=ho)
        session.successor = succ.id
        self.succeeded.append((session.id, succ.id))
        self.save(session)
        self.save(succ)
        if self.journal is not None:
            self.journal.emit("recycle", session=session.id,
                              successor=succ.id, handover=node.id,
                              occupancy=round(session.occupancy, 3))
        return succ, ho, node

    def persist_handover(self, ho, session):
        """Handovers are facts too -- that is what makes them inheritable."""
        fact = Fact(
            "handover %s@%s" % (session.role, session.id[-4:]),
            ho.to_summary(),
            [Evidence("prior-fact", session.id, ho.raw[:600])],
            tags=["handover", session.role],
            provenance=Provenance(session.id, session.role, "handover",
                                  self.clock.now_ms()),
            kind="handover")
        fact, created = self.store.add(fact)
        ho.fact_id = fact.id
        return fact

    # -- teardown ------------------------------------------------------
    def kill(self, session, reason=""):
        self.launcher.kill(session)
        if session.state not in SessionState.TERMINAL:
            session.state = SessionState.DEAD
        session.died_ms = self.clock.now_ms()
        self.save(session)
        if self.journal is not None:
            self.journal.emit("kill", session=session.id, reason=reason)

    def finish(self, session):
        if session.state not in SessionState.TERMINAL:
            session.state = SessionState.DONE
        session.died_ms = self.clock.now_ms()
        self.save(session)
        return session

    def save(self, session):
        try:
            session.save_state()
        except OSError:
            pass

    # -- queries -------------------------------------------------------
    def living(self, role=None):
        out = [s for s in self.sessions.values() if s.alive()]
        if role:
            out = [s for s in out if s.role == role]
        return out

    def dead(self):
        return [s for s in self.sessions.values() if not s.alive()]

    def stats(self):
        live = self.living()
        return {
            "spawned": self.spawn_count,
            "recycled": self.recycle_count,
            "alive": len(live),
            "dead": len(self.dead()),
            "successions": len(self.succeeded),
            "avg_turns": round(
                sum(len(s.turns) for s in self.sessions.values()) /
                float(max(1, len(self.sessions))), 2),
            "max_occupancy": round(max(
                [s.occupancy for s in self.sessions.values()] or [0.0]), 4),
        }
