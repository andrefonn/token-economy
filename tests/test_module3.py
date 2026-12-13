import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from token_economy import hook_guard, runner, skeleton  # noqa: E402

PY = f'"{sys.executable}"'


def bash(cmd, cwd=None):
    return hook_guard.check({"tool_name": "Bash", "tool_input": {"command": cmd},
                             **({"cwd": cwd} if cwd else {})})[0]


class GuardTests(unittest.TestCase):
    def test_blocks_heavy(self):
        for c in ["pytest", "uv run pytest -q", "python -m pytest", "npx jest --watch",
                  "cd backend && pytest", "echo hi; cargo test", "npm run build",
                  "FOO=1 tsc --noEmit", "pnpm test", "ruff check . | tail",
                  "gradle build", "./gradlew check", "gradlew test", "./gradlew lint",
                  r".\gradlew.bat assemble", "gradlew.cmd bundle",
                  r".\gradlew.bat :app:assembleDebug", "./gradlew :app:testDebugUnitTest",
                  "./gradlew :app:lintVitalRelease", "./gradlew :app:bundleRelease",
                  "./gradlew :app:compileDebugKotlin", "./gradlew connectedAndroidTest",
                  "./gradlew clean assembleDebug", "./gradlew -p android assembleDebug",
                  r"cd android && .\gradlew.bat :app:assembleDebug"]:
            self.assertEqual(bash(c), 2, c)

    def test_allows(self):
        for c in ["te run pytest", 'te run "cd backend && pytest"', "uv run te run pytest -q",
                  "git commit -m 'fix pytest'", "ls -la", "echo pytest", "uv run te report",
                  "npm install", "gradlew --version", r".\gradlew.bat --version",
                  "./gradlew tasks", "./gradlew clean", "./gradlew -p test tasks",
                  "./gradlew tasks -x test", 'te run "./gradlew :app:assembleDebug"']:
            self.assertEqual(bash(c), 0, c)

    def test_other_tools_and_garbage_pass(self):
        self.assertEqual(hook_guard.check({"tool_name": "Read", "tool_input": {}})[0], 0)
        self.assertEqual(hook_guard.main("not json")[0], 0)

    def test_antigravity_payload(self):
        p = {"tool_name": "run_command", "tool_input": {"CommandLine": "pytest"}}
        self.assertEqual(hook_guard.check(p)[0], 2)

    def test_raw_read(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "big.py").write_text("x = 1\n" * 200)
            (Path(d) / "small.py").write_text("x = 1\n" * 10)
            self.assertEqual(bash("cat big.py", d), 2)
            self.assertEqual(bash("Get-Content big.py", d), 2)
            self.assertEqual(bash("cat small.py", d), 0)
            self.assertEqual(bash("head -n 20 big.py", d), 0)
            self.assertEqual(bash("Get-Content big.py -TotalCount 50", d), 0)
            self.assertEqual(bash("cat missing.py", d), 0)


PY_SRC = '''"""Modulo de exemplo."""
import os
from typing import List

LIMIT = 10


class Repo:
    """Repositorio."""

    def get(self, key: str) -> int:
        """Busca."""
        a = 1
        b = 2
        c = 3
        d = 4
        e = 5
        return a + b + c + d + e

    def tiny(self) -> int:
        return 1


async def main(args: List[str]) -> None:
    for a in args:
        print(a)
        print(a)
        print(a)
        print(a)
        print(a)
        print(a)
''' + "\n".join(f"# pad {i}" for i in range(200))


TS_SRC = '''import { a } from "./a";
export interface Foo { x: string }

export class Svc {
  constructor(private db: Db) {}

  async load(id: string): Promise<Foo> {
    const s = "}";  // chave em string
    const t = `{ ${id} }`;
    if (!id) {
      throw new Error("x");
    }
    return this.db.get(id);
  }
}

export function calc(cep: string): number {
  let a = 1;
  let b = 2;
  let c = 3;
  let d = 4;
  return a + b + c + d;
}
''' + "\n".join(f"// pad {i}" for i in range(200))


KT_SRC = '''package com.example.app

enum class Status {
    IDLE,
    LOADING,
    DONE,
}

interface UserStore {
    suspend fun findById(id: String): User?
}

data class User(
    val id: String,
    val name: String,
)

data class Account(
    val id: String,
    val type: String,
) {
    fun summarize(): String {
        val a = 1
        val b = 2
        val c = 3
        val d = 4
        val e = 5
        return "$id:$type:${a + b + c + d + e}"
    }
}

object TokenCache {
    fun get(key: String): String? = null
}

class UserRepository(
    private val store: UserStore,
    private val type: String = "default",
) : BaseRepo() {
    companion object {
        const val MAX_RETRY = 3
    }

    suspend fun loadUser(
        id: String,
        forceRefresh: Boolean = false,
    ): User? {
        /* outer /* nested { comment */ still comment */
        val raw = """{"id": "$id", "brace": "}"}"""
        val a = 1
        val b = 2
        val c = 3
        val d = 4
''' + "".join(f'        val step{i} = raw.length + {i}\n' for i in range(160)) + '''        return store.findById(id)
    }

    fun ping(): Boolean {
        return true
    }
}
'''


class SkeletonTests(unittest.TestCase):
    def test_python(self):
        out = skeleton.skeleton_python(PY_SRC)
        self.assertIn("def get(self, key: str) -> int:", out)
        self.assertIn('"""Busca."""', out)
        self.assertIn("async def main(args: List[str]) -> None:", out)
        self.assertIn("omitidas", out)
        self.assertNotIn("a + b + c", out)
        self.assertIn("return 1", out)  # corpo curto fica
        self.assertIn("LIMIT = 10", out)

    def test_braces(self):
        out = skeleton.skeleton_braces(TS_SRC, ".ts")
        self.assertIn("async load(id: string): Promise<Foo> {", out)
        self.assertIn("export function calc", out)
        self.assertNotIn("this.db.get", out)
        self.assertNotIn("let a = 1", out)
        self.assertIn("export interface Foo", out)
        self.assertIn("omitidas", out)

    def test_rust_lifetime_does_not_break(self):
        src = "fn f<'a>(x: &'a str) -> &'a str {\n" + "    let y = 1;\n" * 8 + "    x\n}\n"
        out = skeleton.skeleton_braces(src, ".rs")
        self.assertIn("omitidas", out)

    def test_read_and_path_safety(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "m.py").write_text(PY_SRC)
            out = skeleton.read_skeleton("m.py", root)
            self.assertLess(len(out), len(PY_SRC))
            lines = skeleton.read_lines("m.py", 3, 4, root)
            self.assertEqual(lines.splitlines()[0], "   3| from typing import List")
            with self.assertRaises(skeleton.SkeletonError):
                skeleton.read_skeleton("../../etc/passwd", root)

    def test_kotlin_skeleton(self):
        out = skeleton.skeleton_braces(KT_SRC, ".kt")
        self.assertIn("enum class Status {", out)
        self.assertIn("LOADING,", out)
        self.assertIn("interface UserStore {", out)
        self.assertIn("suspend fun findById(id: String): User?", out)
        self.assertIn("data class User(", out)
        self.assertIn("data class Account(", out)
        self.assertIn("fun summarize(): String {", out)
        self.assertIn("object TokenCache {", out)
        self.assertIn("class UserRepository(", out)
        self.assertIn("companion object {", out)
        self.assertIn("suspend fun loadUser(", out)
        self.assertIn("): User? {", out)
        self.assertIn("fun ping(): Boolean {", out)
        self.assertIn("return true", out)  # corpo curto fica
        self.assertNotIn("store.findById(id)", out)  # corpo longo omitido
        self.assertNotIn("$id:$type:", out)  # corpo longo em data class omitido
        self.assertIn("omitidas", out)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "Repo.kt").write_text(KT_SRC)
            sk = skeleton.read_skeleton("Repo.kt", root)
            self.assertIn("suspend fun loadUser(", sk)
            self.assertIn("omitidas", sk)
            self.assertLess(len(sk), len(KT_SRC))

    def test_small_file_returned_whole(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "s.py").write_text("x = 1\n")
            (Path(d) / "mid.py").write_text("x = 1\n" * 150)
            (Path(d) / "edge200.py").write_text("x = 1\n" * 200)
            self.assertIn("conteudo integral", skeleton.read_skeleton("s.py", Path(d)))
            self.assertIn("conteudo integral", skeleton.read_skeleton("mid.py", Path(d)))
            self.assertIn("conteudo integral", skeleton.read_skeleton("edge200.py", Path(d)))


class ReadGuardTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.root = Path(self.d.name)
        (self.root / "big.py").write_text("x = 1\n" * 250)
        (self.root / "edge201.py").write_text("x = 1\n" * 201)
        (self.root / "edge200.py").write_text("x = 1\n" * 200)
        (self.root / "mid.py").write_text("x = 1\n" * 120)
        (self.root / "small.ts").write_text("x\n" * 10)
        (self.root / "big.kt").write_text("val x = 1\n" * 220)
        (self.root / "mid.kt").write_text("val x = 1\n" * 120)
        (self.root / "build.gradle.kts").write_text("// line\n" * 220)
        (self.root / "notes.md").write_text("x\n" * 500)

    def tearDown(self):
        self.d.cleanup()

    def read(self, tool, **ti):
        return hook_guard.check({"tool_name": tool, "tool_input": ti, "cwd": str(self.root)})

    def test_blocks_whole_big_code_file(self):
        code, msg, kind = self.read("Read", file_path=str(self.root / "big.py"))
        self.assertEqual((code, kind), (2, "read"))
        self.assertIn("read_skeleton", msg)
        self.assertIn("limite 200", msg)
        self.assertEqual(self.read("Read", file_path=str(self.root / "edge201.py"))[0], 2)
        self.assertEqual(self.read("view_file", AbsolutePath=str(self.root / "big.py"))[0], 2)
        self.assertEqual(self.read("Read", file_path="big.py")[0], 2)  # relativo ao cwd
        self.assertEqual(self.read("Read", file_path=str(self.root / "big.kt"))[0], 2)
        self.assertEqual(self.read("Read", file_path=str(self.root / "build.gradle.kts"))[0], 2)

    def test_allows_ranges_small_and_non_code(self):
        p = str(self.root / "big.py")
        self.assertEqual(self.read("Read", file_path=p, offset=10, limit=50)[0], 0)
        self.assertEqual(self.read("view_file", AbsolutePath=p, StartLine=1, EndLine=80)[0], 0)
        self.assertEqual(self.read("Read", file_path=str(self.root / "small.ts"))[0], 0)
        self.assertEqual(self.read("Read", file_path=str(self.root / "mid.py"))[0], 0)
        self.assertEqual(self.read("Read", file_path=str(self.root / "edge200.py"))[0], 0)
        self.assertEqual(self.read("Read", file_path=str(self.root / "mid.kt"))[0], 0)
        self.assertEqual(self.read("Read", file_path=str(self.root / "notes.md"))[0], 0)
        self.assertEqual(self.read("Read", file_path=str(self.root / "ghost.py"))[0], 0)

    def test_huge_or_open_ranges_still_blocked(self):
        p = str(self.root / "big.py")
        self.assertEqual(self.read("Read", file_path=p, limit=5000)[0], 2)
        self.assertEqual(self.read("Read", file_path=p, offset=10)[0], 2)  # sem limite


class ReportTests(unittest.TestCase):
    def test_categories_and_blocks(self):
        from token_economy import telemetry as t
        with tempfile.TemporaryDirectory() as d:
            m = Path(d) / "m.jsonl"
            t.record(m, "run: pytest", t.Usage(input_uncached=10), t.Usage(input_uncached=110))
            t.record(m, "skeleton: a.py", t.Usage(input_uncached=40), t.Usage(input_uncached=100))
            t.record_event(m, "guard-block", kind="read")
            t.record_event(m, "guard-block", kind="run")
            t.record_event(m, "guard-block", kind="run")
            r = t.report(m)
            self.assertEqual(r["by_category"]["te_run"]["tokens_avoided"], 100)
            self.assertEqual(r["by_category"]["skeleton"]["tokens_avoided"], 60)
            self.assertEqual(r["guard_blocks"], {"read": 1, "run": 2})
            self.assertEqual(r["ops"], 2)
            self.assertEqual(t.report(m, since="2999-01-01")["ops"], 0)


class RunnerHardeningTests(unittest.TestCase):
    def test_stdin_closed(self):
        with tempfile.TemporaryDirectory() as d:
            out, rc = runner.run(f"{PY} -c \"input()\"", Path(d), timeout=20)
            self.assertNotEqual(rc, 124)
            self.assertIn("EOFError", out)

    def test_timeout_kills_tree(self):
        with tempfile.TemporaryDirectory() as d:
            out, rc = runner.run(f"{PY} -c \"import time; print('start', flush=True); "
                                 f"time.sleep(60)\"", Path(d), timeout=2)
            self.assertEqual(rc, 124)
            self.assertIn("[TIMEOUT após 2s]", out)
            self.assertIn("start", out)

    def test_ci_env_and_chain(self):
        with tempfile.TemporaryDirectory() as d:
            out, rc = runner.run(f"cd . && {PY} -c \"import os; print(os.environ['CI'])\"",
                                 Path(d))
            self.assertEqual((rc, out), (0, "true"))


if __name__ == "__main__":
    unittest.main()
