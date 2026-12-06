import os
import tempfile
import unittest

from tests.helpers import tmp_home

from nestbase.graph.store import FactStore
from nestbase.graph.node import Fact, Evidence, Status, Tier, Provenance
from nestbase.graph.index import recall, select, render, TitleIndex, tokenize
from nestbase.graph.migrate import export_bundle, import_bundle, verify_bundle
from nestbase.graph.scoring import score_node, rank, explain
from nestbase.core.errors import NodeNotFound, CycleError


class TestStore(unittest.TestCase):
    def setUp(self):
        self.s = FactStore()

    def add(self, title, summary="s", parent=None):
        f = Fact(title, summary, [Evidence("observation", "t", summary)], parent)
        return self.s.add(f)[0]

    def test_add_and_get(self):
        f = self.add("alpha")
        self.assertEqual(self.s.get(f.id).title, "alpha")
        with self.assertRaises(NodeNotFound):
            self.s.get("fact_missing0000")

    def test_duplicate_digest_merges(self):
        a = self.add("same thing", "first")
        b, created = self.s.add(Fact("same thing", "first",
                                     [Evidence("document", "d2", "x")]))
        self.assertFalse(created)
        self.assertEqual(a.id, b.id)
        self.assertEqual(len(self.s.get(a.id).evidence), 2)

    def test_longer_summary_wins_on_merge(self):
        # same digest (title+summary normalise alike) but longer text
        a = self.add("merge target", "short")
        self.s.add(Fact("merge target",
                        "short but with a much longer tail appended here"))
        self.assertIn("appended", self.s.get(a.id).summary)

    def test_status_changes_are_recorded(self):
        f = self.add("x")
        self.s.retract(f.id, "wrong")
        self.assertEqual(self.s.get(f.id).status, Status.RETRACTED)
        self.assertEqual(self.s.get(f.id).revision, 2)
        self.assertFalse(self.s.get(f.id).usable)

    def test_link_and_subtree(self):
        a = self.add("a")
        b = self.add("b", parent=a.id)
        self.assertEqual([n.title for n in self.s.subtree(a.id)], ["a", "b"])
        self.assertEqual([n.title for n in self.s.ancestors(b.id)], ["a"])

    def test_cycle_rejected(self):
        a = self.add("a")
        b = self.add("b", parent=a.id)
        with self.assertRaises(CycleError):
            self.s.link(b.id, a.id)

    def test_self_link_rejected(self):
        a = self.add("a")
        with self.assertRaises(CycleError):
            self.s.link(a.id, a.id)

    def test_persistence_roundtrip(self):
        d = tmp_home()
        p = os.path.join(d, "f.jsonl")
        s1 = FactStore(p)
        f1 = s1.add(Fact("persisted", "y", [Evidence("human", "me", "z")]))[0]
        s2 = FactStore(p)
        self.assertEqual(len(s2), 1)
        self.assertEqual(s2.get(f1.id).summary, "y")

    def test_torn_line_ignored(self):
        d = tmp_home()
        p = os.path.join(d, "f.jsonl")
        s = FactStore(p)
        s.add(Fact("good", "y"))
        with open(p, "a", encoding="utf-8") as fh:
            fh.write('{"op":"add","fact":{"title":')  # truncated write
        s2 = FactStore(p)
        self.assertEqual(len(s2), 1)

    def test_stats_shape(self):
        self.add("a")
        st = self.s.stats()
        for k in ("nodes", "edges", "by_status", "tokens", "events"):
            self.assertIn(k, st)
        self.assertEqual(st["nodes"], 1)

    def test_write_index(self):
        d = tmp_home()
        self.add("idx me")
        p = self.s.write_index(os.path.join(d, "i.json"))
        self.assertTrue(os.path.exists(p))


class TestTokenCost(unittest.TestCase):
    def test_tiers_are_ordered(self):
        f = Fact("a" * 40, "b" * 80, [Evidence("observation", "r", "c" * 160)])
        t = f.token_cost(Tier.TITLE)
        s = f.token_cost(Tier.SUMMARY)
        e = f.token_cost(Tier.EVIDENCE)
        self.assertLess(t, s)
        self.assertLess(s, e)

    def test_evidence_counts_sources(self):
        f = Fact("x", "y", [])
        bare = f.token_cost(Tier.EVIDENCE)
        f.evidence.append(Evidence("observation", "r", "z" * 40))
        self.assertGreater(f.token_cost(Tier.EVIDENCE), bare)


class TestRecall(unittest.TestCase):
    def setUp(self):
        self.s = FactStore()
        for t, sm in (
                ("target runs nginx 1.18", "server banner nginx"),
                ("port 8080 open tomcat", "http connector on 8080"),
                ("tls certificate expires soon", "cert date in 12 days"),
                ("login form at /admin", "admin login surface")):
            self.s.add(Fact(t, sm, [Evidence("tool-output", t[:6], sm)]))

    def test_recall_finds_relevant(self):
        nodes, rep = recall(self.s, "nginx version")
        self.assertEqual(nodes[0].title, "target runs nginx 1.18")
        self.assertEqual(rep["returned"], 1)

    def test_recall_budget_respected(self):
        nodes, rep = recall(self.s, "port", budget_tokens=5)
        self.assertLessEqual(rep["tokens"], 5)

    def test_recall_respects_limit(self):
        nodes, rep = recall(self.s, "target port tls login", limit=2)
        self.assertLessEqual(len(nodes), 2)

    def test_recall_skips_retracted(self):
        f = [n for n in self.s.all() if "nginx" in n.title][0]
        self.s.retract(f.id, "wrong banner")
        nodes, _ = recall(self.s, "nginx")
        self.assertEqual(len(nodes), 0)

    def test_recall_scan_cost_reported(self):
        _, rep = recall(self.s, "nginx")
        self.assertGreater(rep["scan_cost"], 0)

    def test_select_by_depth(self):
        a = self.s.add(Fact("root", "r"))[0]
        b = self.s.add(Fact("child", "c", parent=a.id))[0]
        nodes, rep = select(self.s, [a.id], depth=1)
        self.assertEqual(len(nodes), 2)
        self.assertEqual(rep["nodes"], 2)

    def test_render_markdown(self):
        nodes, _ = recall(self.s, "tls")
        out = render(nodes, Tier.SUMMARY, header="## ctx")
        self.assertIn("## ctx", out)
        self.assertIn("###", out)

    def test_tokenize_handles_cjk(self):
        toks = tokenize("端口扫描 target")
        self.assertTrue(any("端口" in t for t in toks))


class TestBundle(unittest.TestCase):
    def test_roundtrip_and_verify(self):
        s = FactStore()
        a = s.add(Fact("a", "x", [Evidence("observation", "r", "e")]))[0]
        s.add(Fact("b", "y", parent=a.id))
        b = export_bundle(s, {"run": "t"})
        self.assertTrue(verify_bundle(b)["ok"])
        s2 = FactStore()
        res = import_bundle(s2, b)
        self.assertEqual(res["imported"], 2)
        self.assertEqual(len(s2), 2)

    def test_tamper_detected(self):
        s = FactStore()
        s.add(Fact("a", "x"))
        b = export_bundle(s)
        b["nodes"][0]["title"] = "tampered"
        self.assertFalse(verify_bundle(b)["hash_match"])

    def test_bad_format_rejected(self):
        with self.assertRaises(ValueError):
            import_bundle(FactStore(), {"format": "nope"})


class TestScoring(unittest.TestCase):
    def test_confident_beats_uncertain(self):
        a = Fact("a", confidence=1.0)
        b = Fact("b", confidence=0.4)
        self.assertGreater(score_node(a, 0), score_node(b, 0))

    def test_recency_decays(self):
        now = 10000000
        fresh = Fact("f", provenance=Provenance(ts_ms=now))
        old = Fact("o", provenance=Provenance(ts_ms=now - 3600000))
        self.assertGreater(score_node(fresh, now), score_node(old, now))

    def test_retracted_sinks(self):
        a = Fact("a")
        b = Fact("b", status=Status.RETRACTED)
        self.assertGreater(score_node(a, 0), score_node(b, 0))

    def test_explain_has_all_terms(self):
        e = explain(Fact("x"), 1000)
        for k in ("confidence_term", "evidence_term", "recency_term",
                  "centrality_term"):
            self.assertIn(k, e)

    def test_rank_sorted(self):
        nodes = [Fact("a", confidence=0.2), Fact("b", confidence=0.9)]
        out = rank(nodes, 0)
        self.assertEqual(out[0][1].title, "b")


if __name__ == "__main__":
    unittest.main()
