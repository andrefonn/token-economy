import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from token_economy import ledger, runner, telemetry  # noqa: E402

PY = f'"{sys.executable}"'


class RenderTests(unittest.TestCase):
    def test_success_is_never_empty(self):
        raw = "".join(f"compiling module {i} ok\n" for i in range(100)) + "Done in 3s\n"
        out = runner.render(raw, 0)
        self.assertTrue(out.startswith("[OK - exit 0"))
        self.assertIn("ultima linha: Done in 3s", out)
        self.assertEqual(runner.render("", 0).split(" ")[0:3], ["[OK", "-", "exit"])

    def test_small_output_passes_through(self):
        self.assertEqual(runner.render("15 passed in 3s\n", 0), "15 passed in 3s")
        self.assertEqual(runner.render("boom\n", 2), "[exit 2]\nboom")

    def test_failure_with_no_regex_match_falls_back_to_tail(self):
        raw = "\n".join(f"line{i}" for i in range(40))
        out = runner.render(raw, 2)
        self.assertIn("exit 2", out)
        self.assertIn("line39", out)
        self.assertIn("line25", out)
        self.assertNotIn("line24\n", out)  # so 15 linhas

    def test_failure_with_match_uses_filter(self):
        out = runner.render("a\nb\nERROR boom\nc\n", 1)
        self.assertIn("ERROR boom", out)
        self.assertNotIn("ultimas", out)


class RunTests(unittest.TestCase):
    def test_run_records_metrics(self):
        with tempfile.TemporaryDirectory() as d:
            agent = Path(d)
            # 300 linhas distintas: saida realista de build verboso (uma linha repetida
            # de 'x' o tiktoken comprime tanto que a mensagem [OK] custaria mais)
            cmd = f"{PY} -c \"[print('compiling module', i, 'ok') for i in range(300)]\""
            out, rc = runner.run(cmd, agent)
            self.assertEqual(rc, 0)
            self.assertIn("[OK - exit 0", out)
            r = telemetry.report(agent / "metrics.jsonl")
            self.assertEqual(r["ops"], 1)
            self.assertGreater(r["savings_pct"], 50)

    def test_run_propagates_failure(self):
        with tempfile.TemporaryDirectory() as d:
            out, rc = runner.run(f"{PY} -c \"import sys; sys.exit(3)\"", Path(d))
            self.assertEqual(rc, 3)
            self.assertIn("FAIL - exit 3", out)


class LedgerConcurrencyTests(unittest.TestCase):
    def test_parallel_appends_lose_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            led = Path(d) / "LEDGER.md"
            errors = []

            def work(i):
                try:
                    ledger.append(led, f"T{i}", "ok", "f.py", "s", max_entries=50)
                except Exception as e:  # noqa: BLE001
                    errors.append(e)

            ts = [threading.Thread(target=work, args=(i,)) for i in range(30)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            self.assertEqual(errors, [])
            ids = {e["id"] for e in ledger._parse(led.read_text(encoding="utf-8"))}
            self.assertEqual(len(ids), 30)
            self.assertFalse((Path(d) / ".ledger.lock").exists())


if __name__ == "__main__":
    unittest.main()
