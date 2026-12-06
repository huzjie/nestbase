import unittest

from tests.helpers import clock

from nestbase.core.ids import short_id, parse_id, slugify
from nestbase.core.hashing import fnv1a, mix64, derive_seed, uniform, pick, \
    content_digest, Digest
from nestbase.core.clock import FakeClock


class TestIds(unittest.TestCase):
    def test_short_id_is_prefixed_and_stable(self):
        a = short_id("fact", "hello")
        b = short_id("fact", "hello")
        self.assertEqual(a, b)
        self.assertTrue(a.startswith("fact_"))
        self.assertEqual(parse_id(a)[0], "fact")

    def test_unknown_prefix_rejected(self):
        with self.assertRaises(ValueError):
            short_id("nope", "x")

    def test_parse_id_rejects_garbage(self):
        for bad in ("", "nounderscore", "fact_", "FACT_abc"):
            with self.assertRaises(ValueError):
                parse_id(bad)

    def test_slugify(self):
        self.assertEqual(slugify("Hello World / Foo"), "hello-world-foo")
        self.assertEqual(slugify("---"), "unnamed")
        self.assertLessEqual(len(slugify("a" * 200)), 48)


class TestHashing(unittest.TestCase):
    def test_fnv1a_known_value(self):
        # FNV-1a 32 of "" is the offset basis
        self.assertEqual(fnv1a(""), 2166136261)

    def test_mix64_avalanche_on_low_bits(self):
        """The bug this guards: FNV alone gives near-identical values for
        'a:1', 'a:2', ... so modulo streaks. SplitMix64 finalisation must
        spread those values across the whole range."""
        vals = [derive_seed(7, "pick", i) for i in range(1, 10)]
        buckets = set(v % 8 for v in vals)
        self.assertGreater(len(buckets), 4)
        self.assertEqual(len(set(vals)), len(vals))

    def test_derive_seed_deterministic(self):
        self.assertEqual(derive_seed(1, "k", "x"), derive_seed(1, "k", "x"))
        self.assertNotEqual(derive_seed(1, "k", "x"), derive_seed(2, "k", "x"))
        self.assertNotEqual(derive_seed(1, "k", "x"), derive_seed(1, "j", "x"))

    def test_uniform_in_range(self):
        for i in range(500):
            u = uniform(3, "u", i)
            self.assertTrue(0.0 <= u < 1.0)

    def test_uniform_distribution(self):
        """Distribution assertion, not 'it runs' assertion: 2000 samples of a
        finite bucket must land near the expected mean."""
        n = 2000
        hits = sum(1 for i in range(n) if uniform(11, "dist", i) < 0.7)
        ratio = hits / float(n)
        self.assertTrue(0.66 <= ratio <= 0.74, "ratio=%.3f" % ratio)

    def test_pick_bounds(self):
        for i in range(50):
            self.assertIn(pick(1, "p", i, 5), range(5))
        with self.assertRaises(ValueError):
            pick(1, "p", 0, 0)

    def test_content_digest_normalises(self):
        self.assertEqual(content_digest("Hello, World!"),
                         content_digest("hello world"))

    def test_digest_size_counts_tokens(self):
        d = Digest().update("one two three")
        self.assertEqual(d.size, 3)
        self.assertEqual(len(d.value), 16)


class TestClock(unittest.TestCase):
    def test_fake_clock_advances(self):
        c = FakeClock(1000)
        self.assertEqual(c.now_ms(), 1000)
        c.advance(1.5)
        self.assertEqual(c.now_ms(), 2500)

    def test_fake_clock_refuses_backwards(self):
        c = FakeClock(1000)
        with self.assertRaises(ValueError):
            c.advance(-1)

    def test_fake_clock_iso(self):
        self.assertTrue(FakeClock(0).iso().endswith("Z"))


if __name__ == "__main__":
    unittest.main()
