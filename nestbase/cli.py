"""Command line.

Design rules learned the hard way:

* every command that can produce a file takes `--out` and *actually writes it*
  (a table printed to stdout is not an artifact);
* `--json` on everything, because the second consumer of this tool is always a
  script;
* `doctor` must be safe to run anywhere, including inside CI;
* exit codes are meaningful: 0 ok, 1 usage, 2 failure, 3 partial.
"""

import argparse
import json
import os
import sys

from nestbase import __version__
from nestbase import driver


def _p(parser, name, **kw):
    kw.setdefault("default", None)
    parser.add_argument(name, **kw)


def build_parser():
    ap = argparse.ArgumentParser(
        prog="nestbase",
        description="layered fact-graph substrate for long-horizon agents")
    ap.add_argument("--version", action="version",
                    version="nestbase " + __version__)
    sub = ap.add_subparsers(dest="cmd")

    r = sub.add_parser("run", help="run a scenario pack")
    r.add_argument("--pack", default="recon")
    r.add_argument("--ticks", type=int, default=200)
    r.add_argument("--seed", type=int, default=20261206)
    r.add_argument("--root", default="artifacts")
    r.add_argument("--skill", type=float, default=None)
    r.add_argument("--honesty", type=float, default=None)
    r.add_argument("--context-limit", type=int, default=None)
    r.add_argument("--crashes", type=float, default=None,
                   help="fault rate, e.g. 0.2")
    r.add_argument("--config", default=None,
                   help="load a preset from configs/*.yaml; explicit flags win")
    r.add_argument("--echo", action="store_true")
    r.add_argument("--out", default=None, help="write json result here")
    r.add_argument("--json", action="store_true")

    d = sub.add_parser("doctor", help="environment self-check")
    d.add_argument("--json", action="store_true")

    s = sub.add_parser("score", help="run and print the honest scoreboard")
    s.add_argument("--pack", default="recon")
    s.add_argument("--seed", type=int, default=20261206)
    s.add_argument("--ticks", type=int, default=200)
    s.add_argument("--out", default=None)
    s.add_argument("--json", action="store_true")

    sw = sub.add_parser("sweep", help="vary one knob, print a table")
    sw.add_argument("--pack", default="recon")
    sw.add_argument("--knob", default="skill",
                    choices=["skill", "honesty", "context-limit", "crashes"])
    sw.add_argument("--values", default="")
    sw.add_argument("--seed", type=int, default=20261206)
    sw.add_argument("--out", default=None)
    sw.add_argument("--json", action="store_true")

    ab = sub.add_parser("ablate", help="disable one mechanism, compare")
    ab.add_argument("--pack", default="recon")
    ab.add_argument("--seed", type=int, default=20261206)
    ab.add_argument("--out", default=None)
    ab.add_argument("--json", action="store_true")

    g = sub.add_parser("graph", help="inspect a run's fact graph")
    g.add_argument("--run", required=True)
    g.add_argument("--root", default="artifacts")
    g.add_argument("--query", default="")
    g.add_argument("--tier", default="summary",
                   choices=["title", "summary", "evidence"])
    g.add_argument("--limit", type=int, default=10)
    g.add_argument("--json", action="store_true")

    h = sub.add_parser("handover", help="score handover quality from a run")
    h.add_argument("--run", required=True)
    h.add_argument("--root", default="artifacts")
    h.add_argument("--json", action="store_true")

    lib = sub.add_parser("packs", help="list scenario packs")
    lib.add_argument("--json", action="store_true")

    sv = sub.add_parser("serve", help="start the HTTP control plane")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8686)
    return ap


def main(argv=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help()
        return 1
    fn = globals().get("cmd_" + args.cmd)
    if fn is None:
        ap.print_help()
        return 1
    return fn(args)


# -- helpers ------------------------------------------------------------
def _emit(payload, args, text, code=0):
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=1, ensure_ascii=False, default=str))
    elif text:
        print(text)
    out = getattr(args, "out", None)
    if out:
        d = os.path.dirname(os.path.abspath(out))
        if d and not os.path.isdir(d):
            os.makedirs(d)
        with open(out, "w", encoding="utf-8") as fh:
            if out.endswith(".json"):
                json.dump(payload, fh, indent=1, ensure_ascii=False, default=str)
            else:
                fh.write(_table(payload) if isinstance(payload, list) else text)
        print("wrote %s" % out, file=sys.stderr)
    return code


def _table(rows, cols=None):
    if not rows:
        return "(empty)"
    cols = cols or list(rows[0])
    head = " | ".join("%-12s" % c for c in cols)
    sep = "-+-".join("-" * 12 for _ in cols)
    body = [" | ".join("%-12s" % _fmt(r.get(c)) for c in cols) for r in rows]
    return "\n".join([head, sep] + body)


def _fmt(v):
    if isinstance(v, float):
        return "%.4f" % (v,)
    return str(v)


# -- commands -----------------------------------------------------------
def cmd_packs(args):
    from nestbase.scenario.packs import PACKS
    rows = [{"pack": k, "items": len(v["items"]),
             "families": len(v["families"]),
             "goal": v["goal"][:60]} for k, v in sorted(PACKS.items())]
    return _emit(rows, args, _table(rows))


def cmd_run(args):
    profile = {}
    if args.skill is not None:
        profile["skill"] = args.skill
    if args.honesty is not None:
        profile["honesty"] = args.honesty

    cfg = None
    preset_meta = None
    if getattr(args, "config", None):
        from nestbase.config import load_preset
        cfg, preset_meta = load_preset(args.config)
        # A preset sets the *baseline*; anything passed on the command line
        # overrides it, because the flag is the more specific intent.
        if args.seed != 20261206:
            cfg.seed = args.seed
        if args.context_limit:
            cfg.context_limit = args.context_limit
        if args.ticks != 200:
            cfg.max_ticks = args.ticks
        if args.seed == 20261206:
            args.seed = cfg.seed
    elif args.context_limit:
        from nestbase.orchestrator.fleet import FleetConfig
        cfg = FleetConfig(context_limit=args.context_limit, seed=args.seed)

    faults = {"rate": args.crashes} if args.crashes else None
    if faults is None and preset_meta:
        preset_faults = preset_meta.get("faults") or {}
        if preset_faults.get("rate"):
            faults = {"rate": preset_faults["rate"],
                      "kinds": preset_faults.get("kinds") or ["crash"]}

    fleet, res = driver.run(args.pack, ticks=args.ticks, seed=args.seed,
                            root=args.root, config=cfg,
                            profile=_profile(profile), faults=faults,
                            echo=args.echo)
    paths = driver.artifacts(fleet, res)
    payload = {"result": res.summary(), "score": driver.score(fleet, res),
               "artifacts": paths, "run_id": fleet.run_id}
    if preset_meta:
        payload["preset"] = preset_meta
    text = ("\n".join("%-22s %s" % (k, v) for k, v in
                      sorted(res.summary().items()))
            + "\n\nartifacts:\n" + "\n".join("  %s: %s" % kv
                                             for kv in sorted(paths.items())))
    if preset_meta:
        text = "preset: %s\n%s" % (preset_meta["origin"], text)
    return _emit(payload, args, text)


def _profile(d):
    from nestbase.scenario.script import WorkerProfile
    if not d:
        return None
    return WorkerProfile(**d)


def cmd_score(args):
    fleet, res = driver.run(args.pack, ticks=args.ticks, seed=args.seed)
    sc = driver.score(fleet, res)
    return _emit(sc, args, "\n".join("%-18s %s" % (k, v)
                                     for k, v in sorted(sc.items())))


def cmd_sweep(args):
    defaults = {"skill": "0.25,0.40,0.55,0.70,0.85,1.0",
                "honesty": "0.3,0.5,0.7,0.9,1.0",
                "context-limit": "60000,120000,260000,520000",
                "crashes": "0.0,0.1,0.2,0.35,0.5"}
    raw = args.values or defaults[args.knob]
    vals = [v.strip() for v in raw.split(",") if v.strip()]
    rows = []
    for v in vals:
        kw = {"seed": args.seed}
        if args.knob == "skill":
            from nestbase.scenario.script import WorkerProfile
            kw["profile"] = WorkerProfile(skill=float(v))
        elif args.knob == "honesty":
            from nestbase.scenario.script import WorkerProfile
            kw["profile"] = WorkerProfile(honesty=float(v))
        elif args.knob == "context-limit":
            from nestbase.orchestrator.fleet import FleetConfig
            kw["config"] = FleetConfig(context_limit=int(v), seed=args.seed)
        elif args.knob == "crashes":
            kw["faults"] = {"rate": float(v)}
        fleet, res = driver.run(args.pack, **kw)
        sc = driver.score(fleet, res)
        s = res.summary()
        rows.append({args.knob: v, "done": sc["verified_solved"],
                     "false": sc["false_rate"], "usd": round(sc["usd"], 4),
                     "per_solve": sc["usd_per_verified"],
                     "recycled": s["recycled"], "facts": s["facts"],
                     "stop": s["stop"]})
    return _emit(rows, args, _table(rows))


def cmd_ablate(args):
    """Disable one mechanism at a time, in two regimes.

    Regime matters more than the delta. At a wide context window recycling
    never fires, so removing it changes nothing -- which is not evidence that
    it is useless, only that this workload never needs it. At a tight window
    it fires every few items, which is where the rent is paid and the
    handover's value shows up.
    """
    from nestbase.orchestrator.fleet import FleetConfig
    from nestbase.scenario.script import WorkerProfile

    def cases(limit):
        return [
            ("baseline", {"config": FleetConfig(context_limit=limit)}),
            ("no-handover", {"config": FleetConfig(context_limit=limit),
                             "recall": 0.0}),
            ("no-recycle", {"config": FleetConfig(context_limit=10 ** 9)}),
            ("weak-brain", {"config": FleetConfig(context_limit=limit),
                            "profile": WorkerProfile(skill=0.35)}),
            ("no-honesty", {"config": FleetConfig(context_limit=limit),
                            "profile": WorkerProfile(honesty=0.15)}),
        ]

    rows = []
    for regime, limit in (("wide", 260000), ("tight", 7000)):
        base = None
        for name, kw in cases(limit):
            kw = dict(kw)
            kw["seed"] = args.seed
            fleet, res = driver.run(args.pack, **kw)
            sc = driver.score(fleet, res)
            if base is None:
                base = sc["verified_solved"]
            rows.append({"regime": regime, "case": name,
                         "ctx": "unlimited" if limit > 10 ** 8 else limit,
                         "done": sc["verified_solved"],
                         "delta": sc["verified_solved"] - base,
                         "false": sc["false_rate"],
                         "recycled": res.summary()["recycled"],
                         "facts": res.summary()["facts"],
                         "usd": round(sc["usd"], 4)})
    return _emit(rows, args, _table(rows))


def cmd_graph(args):
    from nestbase.core.paths import Home
    from nestbase.graph.store import FactStore
    from nestbase.graph.index import recall, render, TitleIndex
    home = Home(args.root, args.run)
    store = FactStore(home.facts_path)
    if args.query:
        nodes, rep = recall(store, args.query, args.tier, args.limit,
                            index=TitleIndex().build(store))
        text = render(nodes, args.tier, width=200,
                      header="# %d nodes, %d tokens" % (rep["returned"],
                                                        rep["tokens"]))
        return _emit({"report": rep, "nodes": [n.to_dict() for n in nodes]},
                     args, text)
    st = store.stats()
    rows = [{"metric": k, "value": v} for k, v in sorted(st.items())
            if not isinstance(v, dict)]
    return _emit(st, args, _table(rows))


def cmd_handover(args):
    from nestbase.core.paths import Home
    from nestbase.graph.store import FactStore
    home = Home(args.root, args.run)
    store = FactStore(home.facts_path)
    hs = [n for n in store.all() if n.kind == "handover"]
    filled = 0
    for n in hs:
        s = (n.summary or "")
        filled += sum(1 for k in ("DONE=", "DEAD-ENDS=", "NEXT=", "TRAPS=",
                                  "REFS=") if k in s and "UNKNOWN" not in
                      s.split(k)[1][:40])
    total = max(1, len(hs) * 5)
    payload = {"handovers": len(hs), "field_completeness":
               round(filled / float(total), 4),
               "items": [n.id for n in hs][:20]}
    text = "handovers: %d\nfield completeness: %.1f%%\n" % (
        len(hs), 100.0 * filled / total)
    return _emit(payload, args, text)


def cmd_doctor(args):
    checks = _doctor()
    bad = [c for c in checks if not c["ok"]]
    text = "\n".join("[%s] %-28s %s" % ("OK" if c["ok"] else "FAIL", c["name"],
                                        c["detail"]) for c in checks)
    if not args.json:
        print(text)
    return _emit(checks, args, "") or (0 if not bad else 2)


def _doctor():
    import platform
    out = []

    def add(name, fn):
        try:
            ok, detail = fn()
        except Exception as exc:
            ok, detail = False, "%s: %s" % (type(exc).__name__, exc)
        out.append({"name": name, "ok": bool(ok), "detail": detail})

    add("python>=3.8", lambda: (sys.version_info >= (3, 8),
                                platform.python_version()))
    add("stdlib-only import", lambda: (_no_third_party(), "ok"))

    def graph():
        from nestbase.graph.store import FactStore
        from nestbase.graph.node import Fact, Evidence
        s = FactStore()
        f, c = s.add(Fact("probe", "probe summary",
                          [Evidence("observation", "doctor", "probe")]))
        return (c and s.get(f.id).title == "probe", "%d nodes" % len(s))
    add("fact graph", graph)

    def bus():
        from nestbase.bus.journal import Journal
        from nestbase.bus.message import Message, Intent
        j = Journal(None)
        j.emit(Message("s1", "soldier", Intent.HEARTBEAT, "fleet", "beat"))
        return (len(j) == 1, "%d messages" % len(j))
    add("journal bus", bus)

    def handover():
        from nestbase.worker.handover import Handover
        from nestbase.worker.session import Session
        s = Session("soldier", "soldier")
        ho = Handover.from_reply(s, "1. DONE: x\n2. DEAD-ENDS: y\n"
                                    "3. NEXT: z\n4. TRAPS: t\n5. REFS: none")
        return (ho.is_complete(), "5/5 fields")
    add("handover parser", handover)

    def determinism():
        from nestbase.core.hashing import derive_seed
        a = [derive_seed(1, "k", i) for i in range(1, 4)]
        b = [derive_seed(1, "k", i) for i in range(1, 4)]
        return (a == b and len(set(a)) == 3, "stable + distinct")
    add("deterministic seeds", determinism)

    def scenario():
        from nestbase.scenario.packs import PACKS
        return (len(PACKS) >= 4, "%d packs" % len(PACKS))
    add("scenario packs", scenario)

    def endtoend():
        from nestbase import driver
        fleet, res = driver.run("recon", ticks=12, root="artifacts/_doctor")
        return (res.summary()["facts"] > 0 and len(fleet.store) > 0,
                "%d facts in %d ticks" % (len(fleet.store), res.ticks))
    add("end-to-end run", endtoend)
    return out


def _no_third_party():
    banned = ("requests", "numpy", "pandas", "httpx", "openai")
    import importlib.util
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for root, dirs, files in os.walk(os.path.join(here, "nestbase")):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for fn in files:
            if not fn.endswith(".py"):
                continue
            with open(os.path.join(root, fn), encoding="utf-8") as fh:
                for line in fh:
                    s = line.strip()
                    if s.startswith("import ") or s.startswith("from "):
                        for b in banned:
                            if s.startswith("import " + b) or \
                                    s.startswith("from " + b):
                                return False
    return True


def cmd_serve(args):
    from nestbase.server import serve
    return serve(args.host, args.port)


if __name__ == "__main__":
    sys.exit(main())
