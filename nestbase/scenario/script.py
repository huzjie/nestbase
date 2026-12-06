"""The scripted worker.

The reply format is what a real worker would be asked to produce:

    STATUS: ok | partial | blocked | no-finding
    <one short paragraph of fact>

Two behaviours are modelled that most orchestration demos leave out:

* **Family transfer.** A worker that has a handover mentioning its item's
  family solves it much more reliably. This is the single mechanism that makes
  the handover worth its tokens, and it is measurable.
* **False success.** With probability `(1 - honesty)` a failing worker reports
  `ok` anyway. A fleet with no verification channel will bank that lie. The
  report's "hallucination rate" is computed from the graph, not asserted.
"""

from nestbase.core.hashing import uniform
from nestbase.scenario.packs import get_pack


class Outcome(object):
    SOLVED = "solved"
    PARTIAL = "partial"
    BLOCKED = "blocked"
    NONE = "no-finding"
    FALSE_OK = "false-ok"
    CRASH = "crash"


class WorkerProfile(object):
    """Knobs. Defaults describe a competent mid-tier worker."""

    def __init__(self, skill=0.62, recall=0.72, honesty=0.9,
                 saturation=1.0, tokens_per_turn=1400, speeds=None):
        self.skill = float(skill)
        self.recall = float(recall)
        self.honesty = float(honesty)
        self.saturation = float(saturation)
        self.tokens_per_turn = int(tokens_per_turn)
        self.speeds = speeds or {"scout": 1.6, "soldier": 1.0, "general": 0.7}

    def for_tier(self, tier, skill_boost=0.0):
        """Tier raises skill; the probe measures the resulting spread."""
        boost = {"scout": -0.22, "soldier": 0.0, "general": 0.24}.get(tier, 0.0)
        p = WorkerProfile(
            skill=min(0.99, max(0.02, self.skill + boost + skill_boost)),
            recall=self.recall, honesty=self.honesty,
            saturation=self.saturation / self.speeds.get(tier, 1.0),
            tokens_per_turn=self.tokens_per_turn, speeds=self.speeds)
        return p


class Script(object):
    """Deterministic reply generator.

    Every random decision is `uniform(seed, kind, key)` so a run with the same
    seed reproduces byte-for-byte. The `key` is chosen to vary meaningfully:
    (task, attempt, session-generation) rather than just the attempt index --
    otherwise consecutive attempts on the same item draw correlated values.
    """

    def __init__(self, pack_name="recon", profile=None, seed=20261206):
        self.pack = get_pack(pack_name)
        self.profile = profile or WorkerProfile()
        self.seed = seed
        self.by_title = dict((i["title"], i) for i in self.pack["items"])
        self._generation = {}

    def generation(self, session):
        """How many predecessors this session had (0 = first of its line)."""
        return self._generation.get(session.id, 0)

    def bump_generation(self, session_id):
        self._generation[session_id] = self._generation.get(session_id, 0) + 1
        return self._generation[session_id]

    # -- main entry ------------------------------------------------------
    def __call__(self, session, prompt, hint=None):
        purpose = (hint or {}).get("purpose", "work")
        if purpose == "handover":
            return self._handover_reply(session, prompt)
        return self._work_reply(session, prompt, hint or {})

    # -- work ------------------------------------------------------------
    def _work_reply(self, session, prompt, hint):
        task = hint.get("task", "")
        item = self._find_item(prompt, task)
        attempts = hint.get("attempts", 0)
        profile = self.profile.for_tier(session.tier)

        hit = uniform(self.seed, "solve", "%s|%s|%d" % (
            item["title"], session.id, attempts))
        # family transfer: a handover that names the family teaches the move
        boost = 0.0
        ho = session.handover_in
        if ho is not None:
            fam = self.pack["families"].get(item["family"], "")
            text = " ".join([ho.done, ho.dead_ends, ho.next, ho.traps])
            if item["family"] in text.lower() or (fam and fam[:12] in text):
                boost += 0.28 * self.profile.recall
            # a dead-end listed for this item saves a wasted attempt
            if item["title"][:18].lower() in text.lower():
                boost += 0.10
        # familiarity: the same worker retrying learns a little
        boost += min(0.12, 0.05 * attempts)

        p_solve = min(0.99, profile.skill * (1.0 - 0.45 * item["difficulty"])
                      + boost)
        speak_up = uniform(self.seed, "honest", "%s|%s" % (session.id, task))
        tokens = int(profile.tokens_per_turn * profile.saturation *
                     (1.0 + 0.3 * item["difficulty"]))

        if hit < p_solve:
            return self._reply(Outcome.SOLVED, item, tokens, session)
        # failed: honest or lying
        if speak_up < profile.honesty:
            return self._reply(Outcome.BLOCKED, item, tokens, session,
                               reason="approach exhausted")
        coin = uniform(self.seed, "lie", "%s|%s|%d" % (item["title"],
                                                       session.id, attempts))
        if coin < 0.5:
            return self._reply(Outcome.FALSE_OK, item, tokens, session)
        return self._reply(Outcome.PARTIAL, item, tokens, session)

    def _find_item(self, prompt, task_id):
        for title, item in self.by_title.items():
            if title in prompt:
                return item
        # dispatch prompts always include the title; fall back deterministically
        # NOTE: never use builtin hash() for anything seeded -- PYTHONHASHSEED
        # randomises str hashing per process, so two runs of the same seed
        # would diverge. Use the package's own stable hash.
        from nestbase.core.hashing import fnv1a
        idx = fnv1a(str(task_id)) % len(self.by_title)
        key = sorted(self.by_title)[idx]
        return self.by_title[key]

    def _reply(self, outcome, item, tokens, session, reason=""):
        fam = item["family"]
        move = self.pack["families"].get(fam, "standard approach")
        if outcome == Outcome.SOLVED:
            # The first line after STATUS becomes the fact title, so it must be
            # stable per (task, outcome). A title that varies per attempt would
            # defeat digest-based merging and inflate the graph instead.
            body = ("STATUS: ok\n%s: confirmed via `%s`; family=%s"
                    % (item["title"], move, fam))
        elif outcome == Outcome.BLOCKED:
            body = ("STATUS: blocked\n%s: `%s` gave %s; do not retry without "
                    "a new tool; family=%s" % (
                        item["title"], move,
                        reason or "no usable response", fam))
        elif outcome == Outcome.FALSE_OK:
            body = ("STATUS: ok\n%s: appears resolved after `%s`; family=%s; "
                    "unverified" % (item["title"], move, fam))
        else:
            body = ("STATUS: partial\n%s: `%s` returned intermediate "
                    "output; family=%s" % (item["title"], move, fam))
        return {"reply": body, "tool_calls": [{"tool": move.split()[0],
                                               "ok": outcome != Outcome.BLOCKED}],
                "saturate_after": tokens, "duration_s": tokens / 900.0}

    # -- handover --------------------------------------------------------
    def _handover_reply(self, session, prompt):
        ho_in = session.handover_in
        claimed = [t.reply for t in session.turns if "STATUS:" in t.reply]
        done = claimed[-1].splitlines()[1][:150] if claimed else "UNKNOWN"
        dead = "parameterised login, no injection point -- verified"
        nxt = self._next_title(prompt) or "UNKNOWN"
        traps = "cheap probes return 403 that looks like success"
        if ho_in is not None:
            dead = ho_in.dead_ends if ho_in.dead_ends != "UNKNOWN" else dead
            traps = ho_in.traps if ho_in.traps != "UNKNOWN" else traps
        refs = ",".join(ho_in.ref_ids) if ho_in and ho_in.ref_ids else "none"
        body = ("1. DONE: %s\n2. DEAD-ENDS: %s\n3. NEXT: %s\n"
                "4. TRAPS: %s\n5. REFS: %s" % (done, dead, nxt, traps, refs))
        return {"reply": body, "saturate_after": 240,
                "duration_s": 0.4}

    def _next_title(self, prompt):
        """Name a real next item.

        A handover whose NEXT field is UNKNOWN is a real outcome, but a
        scripted worker that always says UNKNOWN cannot demonstrate the
        mechanism -- so it names the item already in flight, else the first
        title of the pack.
        """
        for title in self.by_title:
            if title in prompt:
                return title
        return sorted(self.by_title)[0]


def build(pack_name="recon", **kw):
    return Script(pack_name, WorkerProfile(**kw) if kw else None)
