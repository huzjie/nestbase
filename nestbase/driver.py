"""Run a scenario end to end.

This is the seam between "a library of parts" and "a thing you can run". It
builds a Fleet, wires the scripted brain in as the launcher, seeds the board
from a pack, and returns the result plus the artifacts on disk.

Note the deliberate ordering in `seed_board`: items are added to the backlog
*and* the goal is written as the graph root before any worker starts. A run
whose goal is not a node is a run where nobody can answer "why are we doing
this" from inside the graph.
"""

import os

from nestbase.core.clock import Clock, FakeClock
from nestbase.core.paths import Home
from nestbase.orchestrator.fleet import Fleet, FleetConfig
from nestbase.orchestrator.runner import Runner
from nestbase.orchestrator.report import build_report
from nestbase.scenario.packs import get_pack
from nestbase.scenario.script import Script, WorkerProfile
from nestbase.scenario.events import FailureInjector, FaultyScript, FaultKind
from nestbase.planner.backlog import ItemState


def build(pack_name="recon", root="artifacts", run_id=None, config=None,
          profile=None, seed=20261206, faults=None, fake_clock=True,
          echo=False, recall=None):
    """Construct a ready-to-run fleet for a named pack."""
    pack = get_pack(pack_name)
    clock = FakeClock() if fake_clock else Clock()
    cfg = config or FleetConfig(seed=seed)
    rid = run_id or _unique_run_id(pack_name, seed)
    home = Home(os.path.abspath(root), rid)
    prof = profile or WorkerProfile()
    if recall is not None:
        # ablation hook: 0.0 means "the handover exists but is not applied"
        prof = WorkerProfile(skill=prof.skill, recall=float(recall),
                             honesty=prof.honesty,
                             saturation=prof.saturation,
                             tokens_per_turn=prof.tokens_per_turn)
    script = Script(pack_name, prof, seed=seed)
    if faults:
        inj = FailureInjector(kinds=faults.get("kinds") or [FaultKind.CRASH],
                              rate=faults.get("rate", 0.1),
                              every=faults.get("every", 0), seed=seed)
        brain = FaultyScript(script, inj)
    else:
        inj, brain = None, script
    fleet = Fleet(pack["goal"], brain, home=home, config=cfg, clock=clock,
                  run_id=rid, echo=echo)
    fleet.script = script
    fleet.injector = inj
    seed_board(fleet, pack)
    return fleet


_RUN_SEQ = {"n": 0}


def _unique_run_id(pack_name, seed):
    """A run directory is state, not a scratch dir.

    Reusing "run-<pack>-<seed>" makes a second run in the same process load the
    first run's facts and journal -- which silently poisons ablation tables and
    makes "the same seed gave a different answer" impossible to debug. The id
    is deterministic *within* an invocation and unique *across* invocations
    sharing a root.
    """
    _RUN_SEQ["n"] += 1
    return "run-%s-%s-%02d" % (pack_name, seed, _RUN_SEQ["n"])


def seed_board(fleet, pack):
    """Goal becomes the graph root; items become board entries."""
    root, _ = fleet.write_fact(None, "goal: %s" % pack["goal"].split(";")[0][:80],
                               pack["goal"], tags=["goal"])
    for raw in pack["items"]:
        item = fleet.backlog.add(raw["title"], difficulty=raw["difficulty"],
                                 value=raw["value"], notes=raw["family"])
        item.created_ms = fleet.clock.now_ms()
        _link_family_root(fleet, root, raw["family"])
    return root


def _link_family_root(fleet, root, family):
    title = "family: %s" % (family,)
    existing = None
    for n in fleet.store.all():
        if n.title == title:
            existing = n
            break
    if existing is None:
        existing, _ = fleet.write_fact(
            None, title, fleet.script.pack["families"].get(family, ""),
            parent=root.id, tags=["family", family])
    return existing


def run(pack_name="recon", ticks=200, **kw):
    fleet = build(pack_name, **kw)
    res = Runner(fleet).loop(ticks)
    return fleet, res


def artifacts(fleet, res=None):
    """Write report + snapshot next to the run and return their paths."""
    from nestbase.telemetry.snapshot import take
    d = fleet.home.reports_dir
    os.makedirs(d, exist_ok=True)
    rp = os.path.join(d, "report.md")
    sp = os.path.join(d, "snapshot.json")
    ep = os.path.join(d, "ledger.csv")
    with open(rp, "w", encoding="utf-8") as fh:
        fh.write(build_report(fleet, res))
    take(fleet).write(sp)
    with open(ep, "w", encoding="utf-8") as fh:
        fh.write(fleet.ledger.to_csv())
    fleet.lifecycle and _flush_sessions(fleet)
    return {"report": rp, "snapshot": sp, "ledger": ep}


def _flush_sessions(fleet):
    from nestbase.worker.registry import SessionRegistry
    reg = SessionRegistry(fleet.home)
    for s in fleet.lifecycle.sessions.values():
        reg.upsert(s)
    try:
        reg.flush()
    except OSError:
        pass


def score(fleet, res):
    """The honest scoreboard. Truth comes from the script, not the reply."""
    truth = _truth(fleet)
    solved = [i for i in fleet.backlog.all() if i.state == ItemState.DONE]
    claimed = [i for i in solved if truth.get(i.title) == "solved"]
    false_ok = [i for i in solved if truth.get(i.title) != "solved"]
    return {
        "items": len(fleet.backlog.all()),
        "solved": len(solved),
        "verified_solved": len(claimed),
        "false_success": len(false_ok),
        "false_rate": round(len(false_ok) / float(max(1, len(solved))), 4),
        "abandoned": len([i for i in fleet.backlog.all()
                          if i.state == ItemState.ABANDONED]),
        "usd": fleet.ledger.total(),
        "usd_per_verified": round(fleet.ledger.total() /
                                  max(1, len(claimed)), 6),
        "tokens": fleet.ledger.tokens(),
    }


def _truth(fleet):
    """Re-derive, per item, whether a verification-grade result exists.

    A "verified" solve is one whose fact was written with evidence that the
    script marks as solid (non-empty tool call). This is the honest channel:
    the graph records *what* was claimed, the script records *what was true*.
    """
    out = {}
    for item in fleet.backlog.all():
        good = False
        for fid in item.findings:
            node = fleet.store.maybe(fid)
            if node is None:
                continue
            for e in node.evidence:
                if e.ref and "unverified" not in (e.excerpt or ""):
                    good = True
        for t in out:
            pass
        out[item.title] = "solved" if good else "unverified"
    return out
