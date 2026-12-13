"""Filtro deterministico de logs: ANSI/progresso fora, janela de contexto, dedup por hash."""
from __future__ import annotations

import hashlib
import re

ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07")
PROGRESS = re.compile(r"(\d{1,3}%|[#=>█▏▎▍▌▋▊▉-]{8,}|\bETA\b)")
ERROR = re.compile(
    r"\b(ERROR|FAIL(ED|URE)?|FATAL|CRITICAL|Traceback|panic|Exception)\b|error(\[\w+\])?:|(?m-i:^\s*e:\s+\S)",
    re.IGNORECASE,
)
IGNORED_PATHS = re.compile(r"(node_modules|[\\/]\.venv[\\/]|[\\/]target[\\/]|site-packages)")
PATH_LINE_NUM = re.compile(r"[\w./\\:-]+\.\w+(:\d+(:\d+)?)?")
DIGITS = re.compile(r"\d+")

BEFORE, AFTER = 3, 6
MAX_DUP_LOCATIONS = 5


def clean(text: str) -> list[str]:
    """Remove ANSI; em linhas com \\r (barras de progresso) fica so o ultimo trecho."""
    text = ANSI.sub("", text)
    lines = []
    for raw in text.splitlines():
        line = raw.split("\r")[-1].rstrip()
        if line and PROGRESS.search(line) and not ERROR.search(line) and len(line) < 200 \
                and re.search(r"(\d{1,3}%|[#=>-]{8,})", line):
            continue
        lines.append(line)
    return lines


def signature(line: str) -> str:
    """Hash do erro sem caminho/numeros, para agrupar o 'mesmo' erro em arquivos diferentes."""
    norm = DIGITS.sub("N", PATH_LINE_NUM.sub("<f>", line)).strip().lower()
    return hashlib.sha1(norm.encode()).hexdigest()[:12]


def filter_log(text: str) -> str:
    lines = clean(text)
    hits = [i for i, l in enumerate(lines) if ERROR.search(l) and not IGNORED_PATHS.search(l)]
    if not hits:
        return ""

    seen: dict[str, int] = {}
    first_loc: dict[str, str | None] = {}
    dup_loc_hits: list[tuple[str, str]] = []
    sig_has_other_loc: dict[str, bool] = {}
    kept: list[tuple[int, int]] = []  # janelas [ini, fim) da 1a ocorrencia de cada erro
    for i in hits:
        sig = signature(lines[i])
        loc_match = PATH_LINE_NUM.search(lines[i])
        loc = loc_match.group(0) if loc_match else None
        if sig in seen:
            seen[sig] += 1
            if loc:
                dup_loc_hits.append((sig, loc))
                if loc != first_loc[sig]:
                    sig_has_other_loc[sig] = True
            continue
        seen[sig] = 0
        first_loc[sig] = loc
        sig_has_other_loc[sig] = False
        kept.append((max(0, i - BEFORE), min(len(lines), i + AFTER + 1)))

    # junta janelas sobrepostas para nao duplicar linhas
    merged: list[list[int]] = []
    for s, e in kept:
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])

    out: list[str] = []
    for s, e in merged:
        for l in lines[s:e]:
            if IGNORED_PATHS.search(l) and not ERROR.search(l):
                continue  # frames de dependencias nao ajudam
            out.append(l)
        out.append("--")
    out.pop()

    dup = sum(seen.values())
    if dup:
        dup_locs: list[str] = []
        seen_locs: set[str] = set()
        for sig, loc in dup_loc_hits:
            # omite a localizacao ja exibida na 1a ocorrencia quando ha outros locais
            if sig_has_other_loc[sig] and loc == first_loc[sig]:
                continue
            if loc not in seen_locs:
                seen_locs.add(loc)
                dup_locs.append(loc)
        if dup_locs:
            listed = ", ".join(dup_locs[:MAX_DUP_LOCATIONS])
            extra = len(dup_locs) - MAX_DUP_LOCATIONS
            suffix = f" e +{extra} outros" if extra > 0 else ""
            out.append(f"(+{dup} ocorrências idênticas em: {listed}{suffix})")
        else:
            out.append(f"(+{dup} ocorrências idênticas)")
    return "\n".join(out)
