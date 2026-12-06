"""Tier definitions and pricing.

Three tiers is the smallest ladder that exhibits the real trade-off:

  scout    cheap, fast, narrow context  -> reconnaissance, triage, bulk
  soldier  the default worker           -> volume work
  general  expensive, long context      -> the hard 15%

Prices are per million tokens and are *configuration*, not constants: a run
against a local model sets them to zero and the ledger still works, which
matters because "cost per solve" must stay meaningful when the model is free
and the real budget is wall-clock.
"""


class TierSpec(object):
    __slots__ = ("name", "in_per_mtok", "out_per_mtok", "context_limit",
                 "speed_tok_s", "quality")

    def __init__(self, name, in_per_mtok, out_per_mtok, context_limit,
                 speed_tok_s=60.0, quality=0.6):
        self.name = name
        self.in_per_mtok = float(in_per_mtok)
        self.out_per_mtok = float(out_per_mtok)
        self.context_limit = int(context_limit)
        self.speed_tok_s = float(speed_tok_s)
        self.quality = float(quality)

    def price(self, tokens_in, tokens_out):
        return (tokens_in / 1e6) * self.in_per_mtok + \
               (tokens_out / 1e6) * self.out_per_mtok

    def seconds_for(self, tokens_out):
        return tokens_out / self.speed_tok_s if self.speed_tok_s else 0.0

    def to_dict(self):
        return {k: getattr(self, k) for k in self.__slots__}


DEFAULT_TIERS = {
    "scout": TierSpec("scout", 0.15, 0.60, 32000, speed_tok_s=180.0,
                      quality=0.42),
    "soldier": TierSpec("soldier", 1.00, 3.00, 260000, speed_tok_s=80.0,
                        quality=0.66),
    "general": TierSpec("general", 8.00, 40.00, 200000, speed_tok_s=45.0,
                        quality=0.85),
}


class PriceBook(object):
    def __init__(self, tiers=None):
        self._tiers = dict(tiers or DEFAULT_TIERS)

    def get(self, name):
        if name not in self._tiers:
            raise KeyError("unknown tier: %r" % (name,))
        return self._tiers[name]

    def names(self):
        return list(self._tiers)

    def ladder(self):
        """Tiers ordered cheap -> expensive."""
        return sorted(self._tiers.values(),
                      key=lambda t: t.in_per_mtok + t.out_per_mtok)

    def add(self, spec):
        self._tiers[spec.name] = spec
        return self

    def to_dict(self):
        return dict((k, v.to_dict()) for k, v in self._tiers.items())
