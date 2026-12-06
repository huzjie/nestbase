"""Preset loading: the YAML subset, the schema, and the failure modes.

The interesting tests here are the failure ones. A preset loader that accepts
everything is worse than no loader, because a typo'd knob silently produces a
run that looks fine and measures the wrong thing.
"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from nestbase.config import (ConfigError, build_config, load_preset,
                             load_yaml, parse_yaml)
from nestbase.economy.pricing import TierSpec
from nestbase.orchestrator.fleet import FleetConfig

CONFIG_DIR = os.path.join(ROOT, "configs")


class TestParser(unittest.TestCase):

    def test_nested_mapping(self):
        doc = parse_yaml("a:\n  b:\n    c: 1\n  d: 2\ne: 3\n")
        self.assertEqual(doc, {"a": {"b": {"c": 1}, "d": 2}, "e": 3})

    def test_scalar_types(self):
        doc = parse_yaml("i: 42\nf: 1.5\nt: true\nn: null\ns: hello\n")
        self.assertEqual(doc["i"], 42)
        self.assertEqual(doc["f"], 1.5)
        self.assertIs(doc["t"], True)
        self.assertIsNone(doc["n"])
        self.assertEqual(doc["s"], "hello")

    def test_flow_sequence(self):
        self.assertEqual(parse_yaml("k: [a, b, c]\n")["k"], ["a", "b", "c"])

    def test_flow_sequence_of_numbers(self):
        self.assertEqual(parse_yaml("k: [1, 2, 3]\n")["k"], [1, 2, 3])

    def test_flow_sequence_empty(self):
        self.assertEqual(parse_yaml("k: []\n")["k"], [])

    def test_flow_mapping(self):
        doc = parse_yaml("t: {a: 1, b: two}\n")
        self.assertEqual(doc["t"], {"a": 1, "b": "two"})

    def test_block_sequence(self):
        doc = parse_yaml("k:\n  - one\n  - two\n")
        self.assertEqual(doc["k"], ["one", "two"])

    def test_comment_stripping(self):
        doc = parse_yaml("k: 1  # trailing comment\n# whole line\nm: 2\n")
        self.assertEqual(doc, {"k": 1, "m": 2})

    def test_hash_inside_quotes_is_kept(self):
        doc = parse_yaml('k: "a # b"  # not part of value\n')
        self.assertEqual(doc["k"], "a # b")

    def test_quoted_value_preserves_type(self):
        # A quoted number stays a string; coercion happens per-field later.
        self.assertEqual(parse_yaml("k: '42'\n")["k"], "42")

    def test_empty_document(self):
        self.assertEqual(parse_yaml(""), {})

    def test_blank_lines_ignored(self):
        self.assertEqual(parse_yaml("a: 1\n\n\nb: 2\n"), {"a": 1, "b": 2})

    def test_missing_colon_is_an_error(self):
        with self.assertRaises(ConfigError):
            parse_yaml("just_a_word\n")

    def test_over_indent_is_an_error(self):
        with self.assertRaises(ConfigError):
            parse_yaml("a: 1\n    b: 2\n")

    def test_error_message_carries_line_number(self):
        try:
            parse_yaml("a: 1\nbroken\n", origin="x.yaml")
        except ConfigError as exc:
            self.assertIn("x.yaml:2", str(exc))
        else:
            self.fail("expected ConfigError")


class TestSchema(unittest.TestCase):

    def test_minimal_fleet(self):
        cfg, meta = build_config(parse_yaml("fleet:\n  context_limit: 6000\n"))
        self.assertIsInstance(cfg, FleetConfig)
        self.assertEqual(cfg.context_limit, 6000)
        self.assertEqual(meta["fleet_keys"], ["context_limit"])

    def test_defaults_survive_omitted_keys(self):
        base = FleetConfig()
        cfg, _ = build_config(parse_yaml("fleet:\n  seed: 7\n"))
        self.assertEqual(cfg.seed, 7)
        self.assertEqual(cfg.max_attempts, base.max_attempts)
        self.assertEqual(cfg.context_limit, base.context_limit)

    def test_unknown_fleet_key_is_rejected(self):
        with self.assertRaises(ConfigError) as ctx:
            build_config(parse_yaml("fleet:\n  nope: 1\n"))
        self.assertIn("nope", str(ctx.exception))

    def test_unknown_section_is_rejected(self):
        with self.assertRaises(ConfigError) as ctx:
            build_config(parse_yaml("nonsense:\n  a: 1\n"))
        self.assertIn("nonsense", str(ctx.exception))

    def test_non_strict_allows_extra_sections(self):
        cfg, _ = build_config(parse_yaml("weird:\n  a: 1\n"), strict=False)
        self.assertIsInstance(cfg, FleetConfig)

    def test_bad_int_is_rejected(self):
        with self.assertRaises(ConfigError) as ctx:
            build_config(parse_yaml("fleet:\n  context_limit: lots\n"))
        self.assertIn("context_limit", str(ctx.exception))

    def test_string_int_is_coerced(self):
        cfg, _ = build_config(parse_yaml("fleet:\n  context_limit: '6000'\n"))
        self.assertEqual(cfg.context_limit, 6000)

    def test_float_int_is_coerced(self):
        cfg, _ = build_config(parse_yaml("fleet:\n  context_limit: 6000.0\n"))
        self.assertEqual(cfg.context_limit, 6000)

    def test_bool_for_int_is_rejected(self):
        # ``context_limit: true`` is almost certainly a mistake, not an int.
        with self.assertRaises(ConfigError):
            build_config(parse_yaml("fleet:\n  context_limit: true\n"))

    def test_bad_bool_is_rejected(self):
        with self.assertRaises(ConfigError):
            build_config(parse_yaml("graph:\n  merge_by_digest: maybe\n"))

    def test_tiers_become_tier_specs(self):
        doc = parse_yaml(
            "tiers:\n  tiny: {in_per_mtok: 0.1, out_per_mtok: 0.2,"
            " context_limit: 8000}\n")
        cfg, meta = build_config(doc)
        self.assertEqual(meta["tiers"], ["tiny"])
        spec = cfg.tiers["tiny"]
        self.assertIsInstance(spec, TierSpec)
        self.assertEqual(spec.context_limit, 8000)
        self.assertEqual(spec.in_per_mtok, 0.1)

    def test_tier_unknown_key_is_rejected(self):
        doc = parse_yaml(
            "tiers:\n  tiny: {in_per_mtok: 0.1, typo_here: 2}\n")
        with self.assertRaises(ConfigError):
            build_config(doc)

    def test_budget_maps_to_fleet_fields(self):
        cfg, meta = build_config(
            parse_yaml("budget:\n  usd_limit: 2.5\n"))
        self.assertEqual(cfg.usd_budget, 2.5)
        self.assertEqual(meta["budget"]["usd_limit"], 2.5)

    def test_budget_conflict_is_rejected(self):
        doc = parse_yaml(
            "fleet:\n  usd_budget: 1.0\nbudget:\n  usd_limit: 2.0\n")
        with self.assertRaises(ConfigError) as ctx:
            build_config(doc)
        self.assertIn("usd_budget", str(ctx.exception))

    def test_faults_kinds_parsed_as_list(self):
        doc = parse_yaml("faults:\n  rate: 0.3\n  kinds: [crash, timeout]\n")
        _, meta = build_config(doc)
        self.assertEqual(meta["faults"]["kinds"], ["crash", "timeout"])

    def test_faults_kinds_bare_string(self):
        doc = parse_yaml("faults:\n  kinds: crash\n")
        _, meta = build_config(doc)
        self.assertEqual(meta["faults"]["kinds"], ["crash"])

    def test_faults_kinds_comma_string(self):
        doc = parse_yaml("faults:\n  kinds: crash, timeout\n")
        _, meta = build_config(doc)
        self.assertEqual(meta["faults"]["kinds"], ["crash", "timeout"])

    def test_expected_predicate_strings_kept(self):
        doc = parse_yaml("expected:\n  recycles: '> 0'\n  verified: 9\n")
        _, meta = build_config(doc)
        self.assertEqual(meta["expected"]["recycles"], "> 0")
        self.assertEqual(meta["expected"]["verified"], 9)

    def test_expected_numeric_zero_becomes_string(self):
        # ``recycles: 0`` is a count but the field is a predicate slot.
        _, meta = build_config(parse_yaml("expected:\n  recycles: 0\n"))
        self.assertEqual(meta["expected"]["recycles"], "0")

    def test_handover_section(self):
        doc = parse_yaml("handover:\n  max_inherited_tokens: 300\n")
        _, meta = build_config(doc)
        self.assertEqual(meta["handover"]["max_inherited_tokens"], 300)

    def test_top_level_must_be_mapping(self):
        with self.assertRaises(ConfigError):
            build_config([1, 2, 3])


class TestShippedPresets(unittest.TestCase):
    """Every preset in ``configs/`` must load — they ship with the package."""

    def _presets(self):
        if not os.path.isdir(CONFIG_DIR):
            self.skipTest("no configs directory")
        names = sorted(n for n in os.listdir(CONFIG_DIR)
                       if n.endswith((".yaml", ".yml")))
        if not names:
            self.skipTest("no presets")
        return [os.path.join(CONFIG_DIR, n) for n in names]

    def test_all_presets_load(self):
        for path in self._presets():
            with self.subTest(preset=os.path.basename(path)):
                cfg, meta = load_preset(path)
                self.assertIsInstance(cfg, FleetConfig)
                self.assertEqual(meta["origin"], path)

    def test_default_preset_matches_documented_window(self):
        path = os.path.join(CONFIG_DIR, "default.yaml")
        if not os.path.exists(path):
            self.skipTest("no default preset")
        cfg, _ = load_preset(path)
        self.assertEqual(cfg.context_limit, 260000)

    def test_tight_preset_is_actually_tight(self):
        path = os.path.join(CONFIG_DIR, "tight_context.yaml")
        if not os.path.exists(path):
            self.skipTest("no tight preset")
        cfg, _ = load_preset(path)
        self.assertLess(cfg.context_limit, 10000)

    def test_preset_is_deterministic(self):
        for path in self._presets():
            with self.subTest(preset=os.path.basename(path)):
                a, _ = load_preset(path)
                b, _ = load_preset(path)
                self.assertEqual(a.to_dict(), b.to_dict())

    def test_load_yaml_missing_file(self):
        with self.assertRaises(ConfigError):
            load_yaml(os.path.join(CONFIG_DIR, "does_not_exist.yaml"))


if __name__ == "__main__":
    unittest.main()
