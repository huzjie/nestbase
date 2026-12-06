"""Synthetic boards.

Used by the sweep tooling: to show that a policy's advantage is not an artefact
of one hand-written pack, the same comparison is repeated on generated boards
with controlled difficulty distributions and family counts.
"""

from nestbase.scenario.packs import Item

SYNTH_KINDS = ("easy-heavy", "balanced", "hard-heavy", "long-tail")


def synth_items(kind="balanced", n=24, families=4, seed=20261206):
    if kind not in SYNTH_KINDS:
        raise ValueError("unknown synth kind: %r" % (kind,))
    out = []
    for i in range(1, n + 1):
        fam = "fam%d" % (i % families)
        if kind == "easy-heavy":
            d = 0.2 + 0.1 * (i % 4)
        elif kind == "hard-heavy":
            d = 0.65 + 0.08 * (i % 5)
        elif kind == "long-tail":
            d = 0.9 if i % 9 == 0 else 0.22 + 0.02 * (i % 3)
        else:
            d = 0.25 + 0.55 * ((i * 7 % n) / float(n))
        out.append(Item(title="%s task %02d" % (fam, i), difficulty=d,
                        value=1.0 + (0.6 if d > 0.6 else 0.0), family=fam,
                        hint=""))
    return out


def pack_from_items(goal, items, families=None):
    fams = families or dict((i["family"], "standard approach") for i in items)
    return {"goal": goal, "families": fams, "items": items}
