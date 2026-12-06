# Changelog

Every entry here is either a behaviour change or a **negative result**. The
negative results stay in the file on purpose: a mechanism that wins on every
benchmark is usually a benchmark written around the mechanism, and the honest
record of "this did not pay" is worth more than a clean-looking table.

---

## 1.0.0 — presets are loadable, presets are strict

### The gap this closes

`configs/*.yaml` shipped with 1.0.0 and **nothing read them**. No CLI flag,
no documented API, no test. They were documentation pretending to be
configuration — the worst of both, because a preset that looks runnable but
silently is not costs more time than no preset at all.

`nestbase/config.py` now loads them, and `run --config` wires them in.

### What the loader does

* **A ~100-line YAML subset**, stdlib only: nested mappings, block and flow
  sequences, flow mappings, scalars, comments. No anchors, no multi-document
  streams, no dependencies. Enough for a fleet config, small enough to audit.
* **Strict by default.** An unknown key or section is an `ConfigError` naming
  the file, the line, and the legal alternatives. `strict=False` exists for
  forward-compatible experiment configs; the default is strict because a
  silently-ignored knob produces a clean-looking run that measures the wrong
  thing.
* **Per-field coercion.** `"6000"`, `6000.0` and `6000` all become ints.
  `"lots"` raises. A bool is explicitly *rejected* for an int field, because
  `context_limit: true` is a mistake, not an integer.
* **Duplicate knobs are errors.** `fleet.usd_budget` and `budget.usd_limit`
  are the same field; writing both raises rather than picking one by an
  undocumented precedence rule.
* **Unmodelled sections are still validated.** `faults`, `handover` and
  `expected` are not `FleetConfig` fields, but their shapes are checked and
  they come back in `meta` so a harness can read `expected.recycles: "> 0"`
  as an assertion.

### CLI

```bash
python -m nestbase run --pack recon --config configs/tight_context.yaml
```

Precedence is **flag > preset > default**. A preset is a starting point, not a
lock; passing `--context-limit 4000` alongside `tight_context.yaml` runs at
4000, because the flag is the more specific intent.

### Tests

195 tests (up from 154), of which 41 are new preset tests. Most of the new
ones assert *rejection*: typo'd keys, wrong types, duplicate knobs,
non-mapping sections. Those are the tests that keep the loader worth having.

`examples/11_preset_loading.py` walks the happy path and all four failure
modes end to end.

`scripts/run_examples.py` no longer skips `09_http_control_plane.py`. That
skip is precisely how the hardcoded-`run_id` bug in `/v1/recall` survived
a release: the one example that exercised the HTTP surface was never run.

---

## Negative results (kept, not hidden)

### `saturation` pack: recycling costs more than it saves

At a tight context window, `no-recycle` (given an unlimited window) reaches
**18 verified solves** where `baseline` reaches **9**. The pack is all easy
items, so the recycle overhead — extra spawns, extra handover tokens, a
successor rebuilding context — buys nothing at all.

Reading: recycling is insurance against *running out of window*, and this pack
never does. Documented rather than tuned away, because tuning it away would
mean special-casing the pack.

### `no-verify-global` ablation: a real zero, not a bug

Removing the global verification tier changes nothing on the current suite.
The global tier defends against "a proof that walked to completion but is
wrong", and none of the packs contain such a sample. The delta is honestly
**0**, not a fix waiting to happen.

### `no-handover` at a wide window: also a real zero

At `context_limit=260000` recycling never fires, so disabling handovers has
exactly zero effect. This looks like a broken ablation and is not — it is the
correct answer to "what does handover buy me when nobody is ever recycled".
The informative rows are at 4000/5000, where handover is worth **+3 verified
solves (+60%)**.

---

## Fixed during 1.0.0 hardening

Each of these was a real defect found by measurement, not by inspection.

| symptom | root cause | fix |
|---|---|---|
| same seed, different results across runs | `Session.id` used `time.time_ns()`; class-level counters accumulated across runs | ids injected by `Lifecycle._ordinal`; counters instance-level |
| `script.py` non-deterministic | used builtin `hash()`, which is randomised by `PYTHONHASHSEED` | replaced with `fnv1a64` |
| every finding collapsed into one graph node | `_first_line` took the mandated `STATUS: ok` header as the title, so all replies had the same title | skip `status:` lines when deriving a title |
| facts dropped from 19 to 4 | same collapse as above, seen through the graph size | same fix |
| merge of "same fact, different words" did not work | digest hashed `title + summary`, so reworded facts were distinct | digest hashes `title` only; evidence unions |
| six ablations returned identical numbers | default `run_id` was reused, so graphs and journals from the previous case polluted the next | `_unique_run_id()` per run |
| attempts doubled on recycle, tripping stop-loss | `claim()` counted a recycle as a new attempt | `claim(new_attempt=False)` on recycle; reaper passes `new_attempt=(cause != "stale")` |
| a saturated worker killed by stop-loss lost its handover | stop-loss killed unconditionally | if saturated, only release the item; kill only when not saturated |
| crashed workers were never reaped (`reaped=0`) | `SimLauncher.send()` on a dead handle did not mark the session DEAD | mark `DEAD` and drop the handle; `reaper.sweep()` also scans dead sessions with no successor |
| idle workers were killed as "stuck" | heartbeat compared turn counts only, and an idle worker's turns do not change | heartbeat records a `work` flag; `hist[-1].note != "work"` returns `alive` |
| `no-progress` fired too early | any non-advancing tick counted as no progress | added a `workable` predicate: OPEN/PARTIAL/BLOCKED and `attempts < max_attempts` |
| blocked items were parked forever | sink refused them and nothing retried | `sink.intake(status="partial")` + `release(PARTIAL)` |
| Chinese `坑:` / `陷阱:` handover labels failed to parse | field regex required 2+ Latin characters | regex widened to `[A-Za-z\-_\u4e00-\u9fff ]{1,16}` |
| `report carries undeclared keys: task` | `task` was not in the REPORT schema | added `task` to schema optional; `status` defaults to `"ok"` |
| REPORT was forced to be addressed | protocol required `to` for every intent | only non-REPORT intents require `to` |
| example 09 returned HTTP 404 | `/v1/run` ignored `self.root`; `/v1/recall` hardcoded a `run_id` | use `self.root`; use `r["run_id"]` from the run response |
