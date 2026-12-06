import json
import os
import unittest

from tests.helpers import tmp_home

from nestbase import cli


class TestCli(unittest.TestCase):
    def test_version_flag(self):
        with self.assertRaises(SystemExit) as cm:
            cli.main(["--version"])
        self.assertEqual(cm.exception.code, 0)

    def test_no_command_prints_help(self):
        self.assertEqual(cli.main([]), 1)

    def test_doctor_exit_code(self):
        self.assertIn(cli.main(["doctor", "--json"]), (0, 2))

    def test_packs_json(self):
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            cli.main(["packs", "--json"])
        data = json.loads(buf.getvalue())
        self.assertGreaterEqual(len(data), 4)

    def test_score_out_file(self):
        """The --out flag must actually write. This is a regression test: a
        table-only command that ignores --out produced empty artifacts."""
        d = tmp_home()
        out = os.path.join(d, "score.json")
        cli.main(["score", "--pack", "research", "--ticks", "60",
                  "--out", out, "--json"])
        self.assertTrue(os.path.exists(out))
        with open(out, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertIn("verified_solved", data)

    def test_sweep_writes_rows(self):
        d = tmp_home()
        out = os.path.join(d, "sweep.json")
        cli.main(["sweep", "--pack", "research", "--knob", "skill",
                  "--values", "0.4,0.8", "--out", out, "--json"])
        with open(out, encoding="utf-8") as fh:
            rows = json.load(fh)
        self.assertEqual(len(rows), 2)

    def test_run_writes_json(self):
        d = tmp_home()
        out = os.path.join(d, "run.json")
        cli.main(["run", "--pack", "research", "--ticks", "40",
                  "--root", d, "--out", out, "--json"])
        with open(out, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertIn("result", data)
        self.assertIn("artifacts", data)

    def test_graph_inspect(self):
        import io
        from contextlib import redirect_stdout
        d = tmp_home()
        cli.main(["run", "--pack", "research", "--ticks", "30",
                  "--root", d, "--json"])
        run_id = "run-research-20261206"
        buf = io.StringIO()
        with redirect_stdout(buf):
            cli.main(["graph", "--run", run_id, "--root", d,
                      "--query", "latency", "--json"])
        data = json.loads(buf.getvalue())
        self.assertIn("report", data)


if __name__ == "__main__":
    unittest.main()
