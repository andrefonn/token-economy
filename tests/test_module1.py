import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from token_economy import ledger, log_filter, telemetry  # noqa: E402


def sample_log() -> str:
    lines = ["\x1b[32mBuilding...\x1b[0m", "Downloading [########] 100%\r[########] 100%"]
    for n in range(15):
        lines += ["ok line a", "ok line b", "ok line c", "ok line d",
                  f"src/mod{n}.ts:{10 + n}:5 - error TS2322: Type 'string' is not assignable",
                  "  detail 1", "  detail 2", "filler"] + ["noise"] * 30
    lines += ["  at /proj/node_modules/x/index.js:1", "FAILED tests/test_x.py::test_y"]
    return "\n".join(lines)


class TelemetryTests(unittest.TestCase):
    def test_weights(self):
        u = telemetry.Usage(input_uncached=100, cache_creation=100, cache_read=1000, output=10)
        self.assertEqual(u.volume, 1210)
        self.assertAlmostEqual(u.cost_units, 100 + 125 + 100 + 50)

    def test_from_anthropic(self):
        u = telemetry.Usage.from_anthropic({"input_tokens": 1, "output_tokens": 2,
                                            "cache_read_input_tokens": 3})
        self.assertEqual((u.input_uncached, u.output, u.cache_read), (1, 2, 3))

    def test_record_and_report(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "m.jsonl"
            telemetry.record(path, "x", telemetry.Usage(input_uncached=10),
                             telemetry.Usage(input_uncached=100))
            r = telemetry.report(path)
            self.assertEqual(r["savings_pct"], 90.0)


class FilterTests(unittest.TestCase):
    def test_dedup_and_ansi(self):
        out = log_filter.filter_log(sample_log())
        self.assertNotIn("\x1b", out)
        self.assertEqual(out.count("TS2322"), 1)
        self.assertIn(
            "(+14 ocorrências idênticas em: "
            "src/mod1.ts:11:5, src/mod2.ts:12:5, src/mod3.ts:13:5, "
            "src/mod4.ts:14:5, src/mod5.ts:15:5 e +9 outros)",
            out,
        )
        self.assertIn("FAILED tests/test_x.py", out)

    def test_context_window(self):
        text = "\n".join([
            "p4", "p3", "p2", "p1",
            "ERROR boom",
            "a1", "a2", "a3", "a4", "a5", "a6", "a7",
        ])
        out = log_filter.filter_log(text)
        self.assertEqual(
            out.splitlines(),
            ["p3", "p2", "p1", "ERROR boom", "a1", "a2", "a3", "a4", "a5", "a6"],
        )

    def test_dedup_locations_up_to_five(self):
        lines = [
            "a.ts:1 - error TS1005: ';' expected",
            *["noise"] * 10,
            "a.ts:1 - error TS1005: ';' expected",
            *["noise"] * 10,
            "b.ts:12 - error TS1005: ';' expected",
            *["noise"] * 10,
            "c.ts:8 - error TS1005: ';' expected",
            *["noise"] * 10,
            "c.ts:8 - error TS1005: ';' expected",
            *["noise"] * 10,
            "d.ts:4 - error TS1005: ';' expected",
        ]
        out = log_filter.filter_log("\n".join(lines))
        self.assertEqual(out.count("TS1005"), 1)
        self.assertEqual(
            out.splitlines()[-1],
            "(+5 ocorrências idênticas em: b.ts:12, c.ts:8, d.ts:4)",
        )

    def test_dedup_locations_cap_over_five(self):
        files = [f"f{i}.ts:{i + 1}" for i in range(8)]
        lines = []
        for loc in files:
            lines.append(f"{loc} - error TS2304: Cannot find name 'x'")
            lines.extend(["noise"] * 10)
        out = log_filter.filter_log("\n".join(lines))
        self.assertEqual(
            out.splitlines()[-1],
            "(+7 ocorrências idênticas em: f1.ts:2, f2.ts:3, f3.ts:4, f4.ts:5, f5.ts:6 e +2 outros)",
        )

        # Boundary: exactly 5 distinct collapsed locations should not append "e +N outros"
        lines_five = []
        for loc in files[:6]:
            lines_five.append(f"{loc} - error TS2304: Cannot find name 'x'")
            lines_five.extend(["noise"] * 10)
        out_five = log_filter.filter_log("\n".join(lines_five))
        self.assertEqual(
            out_five.splitlines()[-1],
            "(+5 ocorrências idênticas em: f1.ts:2, f2.ts:3, f3.ts:4, f4.ts:5, f5.ts:6)",
        )

    def test_dedup_no_path_fallback(self):
        lines = [
            "ERROR connection refused",
            *["noise"] * 10,
            "ERROR connection refused",
            *["noise"] * 10,
            "ERROR connection refused",
        ]
        out = log_filter.filter_log("\n".join(lines))
        self.assertEqual(out.splitlines()[-1], "(+2 ocorrências idênticas)")

    def test_kotlin_compiler_errors(self):
        kt_log = "\n".join([
            "w: file:///path/Warn.kt:1:1 Unused import",
            "Note: compiling module app",
            "Example: some prose with e: inside the sentence",
            "See: https://kotlinlang.org",
            "E: Uppercase prose heading",
            "e: file:///path/Foo.kt:42:10 Unresolved reference: bar",
            "    val x = bar()",
            "            ^",
            *["noise"] * 10,
            "e: file:///path/Bar.kt:19:4 Unresolved reference: bar",
            *["noise"] * 10,
            "e: Baz.kt:7:2 Type mismatch: inferred type is String but Int was expected",
        ])
        out = log_filter.filter_log(kt_log)
        self.assertIn("e: file:///path/Foo.kt:42:10 Unresolved reference: bar", out)
        self.assertIn("val x = bar()", out)
        self.assertIn("e: Baz.kt:7:2 Type mismatch", out)
        self.assertIn("(+1 ocorrências idênticas em: file:///path/Bar.kt:19:4)", out)
        self.assertNotIn("w: file:///path/Warn.kt", out)

        prose = "\n".join([
            "Note: all tasks up-to-date",
            "See: docs for details",
            "Example: value e: other",
            "title: build summary",
            "E: Section heading",
            "w: file:///path/Foo.kt:10:2 Unused parameter",
            "e:no_space_after_colon",
        ])
        self.assertEqual(log_filter.filter_log(prose), "")

    def test_no_errors(self):
        self.assertEqual(log_filter.filter_log("all good\n"), "")

    def test_ignored_paths(self):
        self.assertEqual(log_filter.filter_log("Error: x in /p/node_modules/a.js:1"), "")

    def test_big_reduction(self):
        raw = sample_log()
        ratio = telemetry.count_tokens(log_filter.filter_log(raw)) / telemetry.count_tokens(raw)
        self.assertLess(ratio, 0.1)


class LedgerTests(unittest.TestCase):
    def test_sliding_window(self):
        with tempfile.TemporaryDirectory() as d:
            led = Path(d) / "LEDGER.md"
            for i in range(16):
                moved = ledger.append(led, f"T{i}", "Concluido", "a.py", f"fez {i}\nlinha2")
            self.assertEqual([m["id"] for m in moved], ["T0"])
            ids = [e["id"] for e in ledger._parse(led.read_text(encoding="utf-8"))]
            self.assertEqual(ids, [f"T{i}" for i in range(1, 16)])
            arch = (Path(d) / "LEDGER_ARCHIVE.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(json.loads(arch[0])["id"], "T0")
            self.assertLess(led.stat().st_size, 4096)


if __name__ == "__main__":
    unittest.main()
