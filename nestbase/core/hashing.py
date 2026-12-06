"""Stable hashing.

Why not `random`? Because a run that is not reproducible is a run you cannot
debug. Every pseudo-random decision in this package (which worker an item goes
to, whether a simulated failure fires) is derived from
`mix64(fnv1a(seed:kind:key))`. Same seed -> same schedule -> same trace file.

`fnv1a` alone is *not* enough: FNV-1a has poor avalanche on the last byte, so
hashing "a:1", "a:2", ... "a:9" produces values that differ only in their low
bits. Feeding those straight into a modulo creates visible streaks (item 1,2,3
all landing on the same worker). SplitMix64 finalisation fixes that.
"""

_MASK = (1 << 64) - 1
_PRIME = 1099511628211


def fnv1a(data):
    """32-bit FNV-1a over bytes (or str encoded utf-8)."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    h = 2166136261
    for b in data:
        h ^= b
        h = (h * 16777619) & 0xFFFFFFFF
    return h


def fnv1a64(data):
    """64-bit FNV-1a. Better spread for long keys."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    h = 14695981039346656037
    for b in data:
        h ^= b
        h = (h * _PRIME) & _MASK
    return h


def mix64(x):
    """SplitMix64 finaliser: excellent avalanche in 5 ops."""
    x = (x + 0x9E3779B97F4A7C15) & _MASK
    x = ((x ^ (x >> 30)) * 0xBF58476D1CE4E5B9) & _MASK
    x = ((x ^ (x >> 27)) * 0x94D049BB133111EB) & _MASK
    return (x ^ (x >> 31)) & _MASK


def derive_seed(seed, kind, key=""):
    """Reproducible 64-bit value for (seed, kind, key).

    Each part is hashed separately then folded, so appending a digit to `key`
    changes *every* output bit rather than just the low nibble.
    """
    h = fnv1a64(str(seed))
    h = mix64(h ^ fnv1a64(kind))
    h = mix64(h ^ fnv1a64(str(key)))
    return h


def uniform(seed, kind, key=""):
    """Deterministic float in [0, 1) for the triple (seed, kind, key)."""
    return derive_seed(seed, kind, key) / float(1 << 64)


def pick(seed, kind, key, count):
    """Deterministic index in [0, count)."""
    if count <= 0:
        raise ValueError("count must be positive")
    return derive_seed(seed, kind, key) % count


class Digest:
    """Rolling content digest used to detect "same work, different label".

    Long-horizon agents rediscover the same fact constantly. Hashing the
    normalised text lets us merge duplicates without an LLM call.
    """

    __slots__ = ("_h", "_n")

    def __init__(self):
        self._h = 0xCBF29CE484222325
        self._n = 0

    def update(self, text):
        for tok in _normalise(text):
            self._h = mix64(self._h ^ fnv1a64(tok))
            self._n += 1
        return self

    @property
    def value(self):
        return "%016x" % (self._h,)

    @property
    def size(self):
        return self._n

    def __repr__(self):
        return "<Digest %s n=%d>" % (self.value, self._n)


def _normalise(text):
    out, cur = [], []
    for ch in (text or "").lower():
        if ch.isalnum():
            cur.append(ch)
        elif cur:
            out.append("".join(cur))
            cur = []
    if cur:
        out.append("".join(cur))
    return out


def content_digest(text):
    return Digest().update(text).value
