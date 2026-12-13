"""Guardiao PreToolUse: bloqueia comandos de alto volume sem `te run` e leitura bruta grande.

Protocolo (Claude Code): JSON no stdin {tool_name, tool_input:{command}, cwd}; exit 2 bloqueia
e devolve stderr ao agente. Entrada invalida => libera (fail-open: o guardiao nunca deve
quebrar o agente).
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

SHELL_TOOLS = {"bash", "powershell", "run_command", "shell"}
READ_TOOLS = {"read", "view_file", "load_file"}
CODE_EXTS = {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".rs", ".go", ".java", ".cs", ".kt", ".kts"}
READ_CMDS = {"cat", "head", "tail", "type", "get-content", "gc", "more", "less", "bat"}
MAX_RAW_LINES = 150    # leitura via shell
MAX_READ_LINES = 200   # tool Read sem intervalo
MAX_READ_RANGE = 400   # intervalo maximo aceito na tool Read (= MAX_RANGE_LINES do read_lines)
BLOCK_READ_TOOL = (
    "[BLOQUEADO PELO GUARDIÃO DE TOKENS] Arquivo muito longo ({n} linhas, limite 200). "
    "Use a tool MCP read_skeleton(\"{f}\") para inspecionar a estrutura primeiro, ou read_lines "
    "para trechos. Para EDITAR, use Read com offset/limit (máx. 400 linhas): a tool Edit "
    "exige um Read previo e o read_lines do MCP nao conta.")
WRAPPERS = [("uv", "run"), ("uvx",), ("npx",), ("pnpx",), ("bunx",), ("poetry", "run"),
            ("python", "-m"), ("python3", "-m"), ("py", "-m"), ("time",), ("sudo",)]
SIMPLE_HEAVY = {"pytest", "jest", "vitest", "tsc", "eslint", "ruff", "mypy"}
SUBCMD_HEAVY = {
    "npm": {"test", "t", "build", "lint", "run"},
    "pnpm": {"test", "build", "lint", "run", "tsc", "check"},
    "yarn": {"test", "build", "lint"},
    "cargo": {"test", "build", "check", "clippy"},
    "next": {"build"},
}
GRADLE_CMDS = {"gradle", "gradlew"}
GRADLE_EXACT = {"build", "check", "test", "lint", "assemble", "bundle"}
GRADLE_PREFIXES = ("assemble", "test", "lint", "bundle", "compile", "connected")
_GRADLE_VALUE_FLAGS = {
    "-x", "--exclude-task", "-p", "--project-dir", "-b", "--build-file",
    "-c", "--settings-file", "-g", "--gradle-user-home", "-I", "--init-script",
}
BLOCK_RUN = ('[BLOQUEADO PELO GUARDIÃO DE TOKENS] Use: te run "<comando>" '
             "ou a tool MCP run_filtered_command.")
BLOCK_READ = ("[BLOQUEADO PELO GUARDIÃO DE TOKENS] Arquivo com {n} linhas: use a tool MCP "
              "read_skeleton(\"{f}\") e depois read_lines(\"{f}\", inicio, fim).")


def split_segments(cmd: str) -> list[str]:
    """Divide em && || ; | & e quebras de linha, respeitando aspas."""
    segs, cur, quote, i = [], [], "", 0
    while i < len(cmd):
        c = cmd[i]
        if quote:
            cur.append(c)
            quote = "" if c == quote else quote
        elif c in "\"'":
            quote = c
            cur.append(c)
        elif c in ";|&\n":
            segs.append("".join(cur))
            cur = []
            if cmd[i:i + 2] in ("&&", "||"):
                i += 1
        else:
            cur.append(c)
        i += 1
    segs.append("".join(cur))
    return [s.strip() for s in segs if s.strip()]


def tokens_of(seg: str) -> list[str]:
    toks = re.findall(r'"[^"]*"|\'[^\']*\'|\S+', seg)
    return [t.strip("\"'") for t in toks]


def _norm(tok: str) -> str:
    base = re.split(r"[\\/]", tok)[-1].lower()
    for ext in (".exe", ".bat", ".cmd"):
        if base.endswith(ext):
            return base[:-len(ext)]
    return base


def strip_wrappers(toks: list[str]) -> list[str]:
    changed = True
    while toks and changed:
        changed = False
        while toks and re.fullmatch(r"\w+=\S*", toks[0]):
            toks = toks[1:]
            changed = True
        for w in WRAPPERS:
            if [_norm(t) for t in toks[:len(w)]] == list(w):
                toks = toks[len(w):]
                changed = True
                break
    return toks


def _is_gradle_heavy(args: list[str]) -> bool:
    skip_next = False
    for t in args:
        if skip_next:
            skip_next = False
            continue
        if t.startswith("-"):
            if t in _GRADLE_VALUE_FLAGS:
                skip_next = True
            continue
        # Remove prefixo de modulo (:app:assembleDebug -> assembledebug)
        task = t.rsplit(":", 1)[-1].lower()
        if task in GRADLE_EXACT or task.startswith(GRADLE_PREFIXES):
            return True
    return False


def is_heavy(toks: list[str]) -> bool:
    if not toks:
        return False
    head = _norm(toks[0])
    if head in SIMPLE_HEAVY:
        return True
    if head in GRADLE_CMDS:
        return _is_gradle_heavy(toks[1:])
    sub = next((t.lower() for t in toks[1:] if not t.startswith("-")), "")
    return sub in SUBCMD_HEAVY.get(head, set())


def _limit(seg: str) -> int | None:
    m = re.search(r"-(?:TotalCount|Head|First|Tail)\s+(\d+)", seg, re.I) \
        or re.search(r"(?:^|\s)-n\s*\+?(\d+)", seg) or re.search(r"(?:^|\s)-(\d+)\b", seg)
    return int(m.group(1)) if m else None


def raw_read_violation(toks: list[str], seg: str, cwd: str) -> tuple[str, int] | None:
    if not toks or _norm(toks[0]) not in READ_CMDS:
        return None
    limit = _limit(seg)
    if limit is not None and limit <= MAX_RAW_LINES:
        return None
    for t in toks[1:]:
        if t.startswith("-") or Path(t).suffix.lower() not in CODE_EXTS:
            continue
        p = Path(t) if Path(t).is_absolute() else Path(cwd) / t
        try:
            n = sum(1 for _ in p.open("rb"))
        except OSError:
            continue
        if n > MAX_RAW_LINES:
            return t, n
    return None


def count_lines(path: Path) -> int | None:
    try:
        with path.open("rb") as f:
            return sum(1 for _ in f)
    except OSError:
        return None


def range_span(ti: dict) -> int | None:
    """Tamanho do intervalo pedido a uma tool de leitura; None = ilimitado/ausente."""
    def num(*keys):
        for k in keys:
            if isinstance(ti.get(k), int) and not isinstance(ti.get(k), bool):
                return ti[k]
        return None

    limit = num("limit")
    if limit is not None:
        return limit
    start, end = num("start_line", "StartLine"), num("end_line", "EndLine")
    if start is not None and end is not None:
        return end - start + 1
    return None  # so offset, ou nada: segue lendo o arquivo todo


def check_read(ti: dict, cwd: str) -> tuple[int, str, str]:
    raw = ti.get("file_path") or ti.get("path") or ti.get("AbsolutePath") or ti.get("TargetFile")
    if not raw or Path(raw).suffix.lower() not in CODE_EXTS:
        return 0, "", ""  # docs, imagens, PDFs, json: fora do escopo do esqueleto
    span = range_span(ti)
    if span is not None and span <= MAX_READ_RANGE:
        return 0, "", ""
    p = Path(raw) if Path(raw).is_absolute() else Path(cwd) / raw
    n = count_lines(p)
    if n is None or n <= MAX_READ_LINES:
        return 0, "", ""
    return 2, BLOCK_READ_TOOL.format(n=n, f=raw), "read"


def check(payload: dict) -> tuple[int, str, str]:
    """Retorna (exit_code, mensagem, tipo_de_bloqueio)."""
    tool = str(payload.get("tool_name", "")).lower()
    ti = payload.get("tool_input") or {}
    cwd = payload.get("cwd") or ti.get("Cwd") or os.getcwd()
    if tool in READ_TOOLS:
        return check_read(ti, cwd)
    if tool not in SHELL_TOOLS:
        return 0, "", ""
    cmd = ti.get("command") or ti.get("CommandLine") or ""
    for seg in split_segments(cmd):
        toks = strip_wrappers(tokens_of(seg))
        if toks[:2] == ["te", "run"]:
            continue  # o conteudo entre aspas de `te run "..."` ja passa pelo filtro
        if is_heavy(toks):
            return 2, BLOCK_RUN, "run"
        v = raw_read_violation(toks, seg, cwd)
        if v:
            return 2, BLOCK_READ.format(n=v[1], f=v[0]), "read"
    return 0, "", ""


def main(stdin_text: str) -> tuple[int, str, str]:
    try:
        payload = json.loads(stdin_text)
        if not isinstance(payload, dict):
            return 0, "", ""
    except (json.JSONDecodeError, ValueError):
        return 0, "", ""
    return check(payload)
