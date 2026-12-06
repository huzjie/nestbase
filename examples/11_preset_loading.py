"""Presets as code: load a configs/*.yaml, then prove it is what it claims.

    python examples/11_preset_loading.py

The point of this example is the *validation*, not the loading. A loader that
silently ignores a typo is worse than no loader, so this walks through both
the happy path and the four failure modes you actually hit.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from nestbase.config import (ConfigError, build_config, load_preset,
                             parse_yaml)


def show_preset(name):
    path = os.path.join(ROOT, "configs", name)
    cfg, meta = load_preset(path)
    print("  %-22s ctx=%-7d seed=%-9d attempts=%d sessions=%d" % (
        name, cfg.context_limit, cfg.seed, cfg.max_attempts,
        cfg.max_sessions))
    if meta["tiers"]:
        print("  %-22s tiers=%s" % ("", ", ".join(meta["tiers"])))
    if meta["faults"]:
        print("  %-22s faults rate=%s kinds=%s" % (
            "", meta["faults"].get("rate"), meta["faults"].get("kinds")))
    if meta["expected"]:
        print("  %-22s expected=%s" % ("", meta["expected"]))
    return cfg, meta


def main():
    print("--- every shipped preset loads ---")
    for name in ("default.yaml", "tight_context.yaml", "wide_context.yaml",
                 "flaky_env.yaml", "cheap_probe.yaml"):
        path = os.path.join(ROOT, "configs", name)
        if not os.path.exists(path):
            print("  %-22s (missing, skipped)" % (name,))
            continue
        show_preset(name)

    print("\n--- a preset is data, so you can diff two of them ---")
    tight, _ = load_preset(os.path.join(ROOT, "configs/tight_context.yaml"))
    wide, _ = load_preset(os.path.join(ROOT, "configs/wide_context.yaml"))
    a, b = tight.to_dict(), wide.to_dict()
    for key in sorted(a):
        if a[key] != b[key]:
            print("  %-18s tight=%-10s wide=%s" % (key, a[key], b[key]))

    print("\n--- the YAML subset is deliberately small ---")
    doc = parse_yaml(
        "# comment\n"
        "fleet:\n"
        "  context_limit: 6000   # inline comment\n"
        "faults:\n"
        "  kinds: [crash, timeout]\n"
        "tiers:\n"
        "  tiny: {in_per_mtok: 0.10, out_per_mtok: 0.40, context_limit: 8000}\n"
    )
    print("  parsed:", doc)
    print("  ^ nested maps, scalars, flow seq, flow map, comments.")
    print("    No anchors, no multi-doc, no lists of maps. Enough for a fleet.")

    print("\n--- four failures you will actually hit ---")
    cases = [
        ("typo in a key", "fleet:\n  context_limt: 6000\n"),
        ("wrong type", "fleet:\n  context_limit: lots\n"),
        ("unknown section", "fllet:\n  context_limit: 1\n"),
        ("budget declared twice",
         "fleet:\n  usd_budget: 1.0\nbudget:\n  usd_limit: 2.0\n"),
    ]
    for label, text in cases:
        try:
            build_config(parse_yaml(text, origin="<inline>"))
        except ConfigError as exc:
            print("  %-24s -> %s" % (label, exc))
        else:
            print("  %-24s -> ACCEPTED (this would be a bug)" % (label,))

    print("\n--- a preset drives a real run ---")
    from nestbase import driver
    import tempfile
    fleet, res = driver.run("recon", ticks=200, root=tempfile.mkdtemp(),
                            config=tight)
    sc = driver.score(fleet, res)
    print("  tight_context.yaml + recon:")
    print("    recycled=%d verified=%d/%d usd_per_verified=$%.4f" % (
        res.summary()["recycled"], sc["verified_solved"], sc["items"],
        sc["usd_per_verified"]))
    print("  ^ a 6000-token window forces recycling; that is the whole point"
          " of the preset.")

    print("\n--- and the override order is: flag > preset > default ---")
    print("  python -m nestbase run --pack recon \\")
    print("      --config configs/tight_context.yaml --context-limit 4000")
    print("  ^ the flag wins. A preset is a starting point, not a lock.")


if __name__ == "__main__":
    main()
