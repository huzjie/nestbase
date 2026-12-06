# nestbase

**A layered fact-graph substrate for long-horizon agent fleets.**

Three primitives, each of which exists because its absence breaks long runs in
a specific way:

| primitive | what it is | the failure it prevents |
|---|---|---|
| `spawn` | a worker is a **session with a lifetime**, not an object | "the agent died" becomes unimplementable — no successor, no handover |
| `say` | an **append-only journal** with per-consumer cursors | broadcast-in-a-shared-conversation: unordered, unaddressed, unreplayable |
| `recall` | knowledge in a **three-tier graph** (title → summary → evidence) | one wrong fact poisons every successor; reading everything burns the context you just freed |

Zero dependencies. Python 3.8+. Standard library only, verified by `doctor`.

---

## 30-second tour

```bash
python -m nestbase doctor              # 8 self-checks, no network
python -m nestbase packs              # 4 scenario packs
python -m nestbase run --pack recon   # run it, write artifacts/runs/<id>/
python -m nestbase score --pack recon # honest scoreboard
python -m nestbase ablate --pack recon# which mechanism actually pays
python -m nestbase serve              # HTTP control plane on :8686
```

A run leaves behind, in `artifacts/runs/<run_id>/`:

```
run.json                 goal + config fingerprint
events.jsonl             every dispatch / recycle / reap, ordered
graph/facts.jsonl        append-only fact log (source of truth)
journal/messages.jsonl   every utterance, sequenced
sessions/<id>/turns.jsonl
reports/report.md        the artifact a human reads
reports/snapshot.json
reports/ledger.csv       cost per call, paste into a spreadsheet
```

### Presets

`configs/*.yaml` are real, loadable presets — not documentation. Pass one with
`--config`; explicit flags override the preset, because the flag is the more
specific intent:

```bash
python -m nestbase run --pack recon --config configs/tight_context.yaml
python -m nestbase run --pack recon --config configs/tight_context.yaml \
    --context-limit 4000        # flag wins over the preset's 6000
```

The loader is 300 lines of stdlib and deliberately **strict**:

```python
from nestbase.config import load_preset, ConfigError

cfg, meta = load_preset("configs/tight_context.yaml")
# cfg  -> a FleetConfig you can hand straight to driver.run()
# meta -> graph / bus / budget / faults / handover / expected, unmodelled
#         but validated, so a harness can read `expected` assertions
```

| behaviour | why |
|---|---|
| unknown key is an **error**, not a warning | a typo'd knob otherwise produces a clean-looking run that measures the wrong thing |
| type coercion is per-field and explicit | `"6000"` and `6000.0` both become ints; `"lots"` raises with file, line, and key |
| `budget.usd_limit` and `fleet.usd_budget` are one knob | writing both is a config error rather than a silent precedence rule |
| sections are validated even when not modelled | `faults.kinds: [crash]` is checked as a list now, so a harness does not discover it later |

Typical failure message — it names the file *and* the legal alternatives:

```
configs/mine.yaml:fleet: unknown key 'context_limt'
  (known: context_limit, heartbeat_ttl_ms, max_attempts, max_sessions, ...)
```

---

## Measured, not asserted

Numbers below come from `python -m nestbase score` on this commit. Every one is
reproducible from a seed; `tests/test_orchestrator.py::test_deterministic_across_runs`
pins it.

Default fleet (context 260k), four packs:

| pack | items | verified | false-success | $ total | $ / verified | facts | stop |
|---|---|---|---|---|---|---|---|
| recon | 12 | 11 | 0.08 | 0.6311 | 0.0574 | 19 | complete |
| research | 8 | 8 | 0.00 | 0.8212 | 0.1027 | 17 | complete |
| saturation | 18 | 18 | 0.00 | 0.6166 | 0.0343 | 7 | complete |
| flaky | 13 | 12 | 0.08 | 0.6195 | 0.0516 | 12 | complete |

The `facts` column is the size of the fact graph at run end — the number that
tells you whether the fleet *accumulated* knowledge or just churned sessions.

Squeeze the context window and recycling has to earn its keep. Same pack
(`recon`), only `context_limit` changes:

| context_limit | verified | recycles | spawns | $ / verified |
|---|---|---|---|---|
| 5 000 | 7 / 12 | 8 | 17 | 0.1024 |
| 6 000 | 7 / 12 | 7 | 16 | 0.0892 |
| 6 500 | 11 / 12 | 2 | 10 | 0.0597 |
| 12 000 | 11 / 12 | 0 | 8 | 0.0574 |
| 260 000 | 11 / 12 | 0 | 8 | 0.0574 |

Read the bottom two rows together: past ~12k the window is never the
constraint, so recycling and handover cost exactly nothing — because they
never fire. The interesting column is `recycles`, and it only moves between
5 000 and 6 500.

---

## The three-tier graph, concretely

```python
from nestbase.graph import FactStore, Fact, Evidence, recall, Tier

g = FactStore("facts.jsonl")
g.add(Fact("target runs nginx 1.18",
           "Server header on :8080 shows nginx/1.18.0",
           [Evidence("tool-output", "curl -I http://10.20.0.11:8080",
                     "Server: nginx/1.18.0")]))

# cheap: want the shape of what you know -> titles only
titles, rep = recall(g, "nginx", Tier.TITLE)
# 1 node, 9 tokens, scanned 4 titles for 4 nodes

# expensive: you actually need the proof -> descend
nodes, rep = recall(g, "nginx", Tier.EVIDENCE, budget_tokens=400)
```

Three behaviours matter more than the API:

**Retraction, not deletion.** `g.retract(id, "wrong banner")` quarantines the
fact and keeps the trail. A fleet where the only options are keep/delete will
keep the lie, because deleting it also deletes the lesson.

**Merge by digest.** The same finding asserted twice becomes one node with
union evidence. Without this, hour six is five spellings of one fact and no
context left.

**Every read reports what it cost.** `recall` returns `tokens`,
`scan_cost`, and `budget`, so "we saved 90% of context" is a number you can
check instead of a claim.

---

## Handovers: the part that makes recycling honest

A recycled worker must leave a successor a note in five labelled fields:
`DONE / DEAD-ENDS / NEXT / TRAPS / REFS`. `UNKNOWN` is an acceptable value;
silence is not, because a successor can act on UNKNOWN and cannot act on a
confident lie.

```
1. DONE: found /admin, 200 with a working login form
2. DEAD-ENDS: sqli on login — parameterised, do not retry
3. NEXT: enumerate /api/v1
4. TRAPS: 403 on /admin looks like blocking, it is an auth prompt
5. REFS: fact_fhrclg6zzb3n
```

The handover is written into the graph as a `handover` node, so it is
inheritable, searchable, and auditable after the run. `python -m nestbase
handover --run <id>` prints field completeness across every handover.

---

## Doctrine: every rule has a failure behind it

| rule | why it exists |
|---|---|
| cheapest-first | bank certain wins while budget is cheap; fund the hard attempt later |
| stop-loss at 3 | a third identical failure is a strategy problem, not a model problem |
| escalate on hard ≥ 0.75 | retrying a weak model on a hard task is the most expensive mistake available |
| rescue partial near deadline | a banked partial is paid-for value; a deadline is not a reason to lose it |
| budget tail: only cheap work starts | in the last 15%, a hard start is a guaranteed write-off |

`doctrine.reference_rules()` returns them as predicates; `Decision` records
which one fired for every item, so a postmortem is a log read, not a
reconstruction.

---

## What `ablate` is for

```
python -m nestbase ablate --pack recon
```

Disables one mechanism at a time and reports the delta. Two honest outcomes
are possible and both are useful:

* the mechanism pays (positive delta when removed) — keep it;
* the mechanism costs more than it saves **at this context limit** — then the
  table says so, and the fix is a policy change, not a code change.

At `context_limit=260000` recycling never fires (workers finish before they
fill), so disabling handovers is free and the delta is **0** — that is not a
bug, it is the correct answer to "what does handover buy me when nobody is
ever recycled". At `context_limit=4000` and `5000`, recycling fires on every
run and the picture changes:

| context_limit | baseline verified | no-handover | no-recycle (∞ window) |
|---|---|---|---|
| 4 000 | 8 | 5 | 8 |
| 5 000 | 8 | 5 | 8 |

Two things to notice. First, **−3 verified solves (−37%)** when you recycle
without a handover: the successor restarts from zero and re-walks the
dead-ends its predecessor already eliminated. Second, `no-recycle` ties the
baseline at 8 — which looks like "recycling is useless" until you remember
`no-recycle` is granted an unlimited window and never faces the problem in the
first place. The honest reading is: **recycling is rent you pay for surviving
a small window**, and the report prints both sides.

With `saturation` the rent is not worth paying: at a tight window
`no-recycle 18 > base 9`. That pack is all easy items, so the recycle overhead
(more spawns, more handover tokens) buys nothing. This is recorded in
`CHANGELOG.md` as a negative result rather than hidden — a mechanism that
always wins on every benchmark is usually a benchmark that was written around
the mechanism.

---

## Layout

```
nestbase/
  core/         ids, clock, hashing (SplitMix64), paths, errors
  graph/        node, store (event-sourced), index, scoring, migrate, scoreboard
  worker/       session, launcher (sim / subprocess / replay), lifecycle, handover, registry
  bus/          journal, message, channels, cursor, protocol
  planner/      backlog, doctrine, dispatcher, priority
  economy/      pricing, ledger, budget, router
  watchdog/     heartbeat, reaper, keypool, quota
  telemetry/    events, snapshot, timeline
  orchestrator/ fleet, runner, sink, report
  scenario/     packs, script (deterministic brain), synth, events (faults)
  eval/         suite, rubric, report
  server.py     stdlib HTTP control plane
  config.py     preset loader (mini-YAML + strict schema)
  cli.py        12 subcommands
```

64 Python modules in the package (88 counting tests, examples and scripts),
no third-party imports. `doctor` fails the build if one appears.

---

## Real launchers

`SimLauncher` is for measurement. For a live fleet:

```python
from nestbase.worker.launcher import SubprocessLauncher, RecordingLauncher

launcher = RecordingLauncher(
    SubprocessLauncher(["claude", "--print"], timeout_s=300),
    "artifacts/exchanges.jsonl")
```

Every exchange is recorded, so a live incident can be replayed offline with
`ScriptedLauncher("artifacts/exchanges.jsonl")`. That is the difference between
"we think the handover was bad" and "here is the handover, here is what the
successor did with it".

---

## Limits, stated plainly

* Retrieval is lexical (idf-weighted overlap). Fine up to a few thousand
  nodes; swap `TitleIndex` behind the same signature for embeddings.
* The scripted worker is a model of a worker, not a worker. It exists so
  orchestration changes are measurable; the launcher interface is where a real
  model goes.
* Cost numbers are per-tier arithmetic. A provider's cached-input discount
  will make real bills smaller and the *shape* of the comparison unchanged.
* `recycle_churn > 2.5` means the context limit is too small for the item
  size — the rubric fails the run rather than pretending it passed.

## License

MIT.
