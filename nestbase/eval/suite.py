"""A tiny suite runner: cases in, scores out, deterministic."""

from nestbase import driver


class Case(object):
    def __init__(self, name, pack="recon", ticks=200, seed=20261206,
                 **kw):
        self.name = name
        self.pack = pack
        self.ticks = ticks
        self.seed = seed
        self.kw = kw

    def run(self):
        fleet, res = driver.run(self.pack, ticks=self.ticks, seed=self.seed,
                                **self.kw)
        return fleet, res


class Suite(object):
    def __init__(self, name="default"):
        self.name = name
        self.cases = []

    def add(self, case):
        self.cases.append(case)
        return self

    def default(self):
        for name, pack in (("recon", "recon"), ("research", "research"),
                           ("saturation", "saturation"), ("flaky", "flaky")):
            self.add(Case(name, pack=pack))
        return self

    def run(self):
        rows = []
        for c in self.cases:
            fleet, res = c.run()
            sc = driver.score(fleet, res)
            sc["case"] = c.name
            sc["pack"] = c.pack
            sc["stop"] = res.summary()["stop"]
            sc["recycled"] = res.summary()["recycled"]
            sc["spawns"] = res.summary()["sessions"]
            sc["facts"] = res.summary()["facts"]
            rows.append(sc)
        return rows


def run_case(name="recon", pack=None, **kw):
    return Case(name, pack=pack or name, **kw).run()
