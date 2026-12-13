"""LEDGER.md com janela deslizante: ultimas N entradas em claro, o resto vai para JSONL."""
from __future__ import annotations

import contextlib
import json
import os
import time
from pathlib import Path

MAX_ENTRIES = 15
HEADER = "# LEDGER (append-only, janela de 15 entradas; historico em LEDGER_ARCHIVE.jsonl)\n"


def _parse(text: str) -> list[dict]:
    entries: list[dict] = []
    cur: dict | None = None
    for line in text.splitlines():
        if line.startswith("### "):
            task_id, _, status = line[4:].partition(" | ")
            cur = {"id": task_id.strip(), "status": status.strip(), "files": "", "summary": ""}
            entries.append(cur)
        elif cur is not None and line.startswith("files: "):
            cur["files"] = line[7:]
        elif cur is not None and line.startswith("summary: "):
            cur["summary"] = line[9:]
    return entries


def _render(entries: list[dict]) -> str:
    body = "".join(
        f"### {e['id']} | {e['status']}\nfiles: {e['files']}\nsummary: {e['summary']}\n"
        for e in entries
    )
    return HEADER + body


def _one_line(s: str) -> str:
    return " ".join(s.split())  # entradas de 3 linhas fixas: quebra de linha corromperia o parse


@contextlib.contextmanager
def _lock(ledger: Path, timeout: float = 10.0, stale: float = 30.0):
    """Lock via criacao exclusiva de .ledger.lock (portavel); retry a cada 100 ms.
    Lock mais velho que `stale` segundos e de processo morto: e removido."""
    lock = ledger.with_name(".ledger.lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            break
        except (FileExistsError, PermissionError):
            # Windows: lock em 'delete pending' devolve PermissionError, nao FileExistsError
            try:
                if time.time() - lock.stat().st_mtime > stale:
                    lock.unlink()
                    continue
            except (FileNotFoundError, PermissionError):
                pass
            if time.monotonic() > deadline:
                raise TimeoutError(f"lock do ledger ocupado: {lock}")
            time.sleep(0.1)
    try:
        yield
    finally:
        with contextlib.suppress(FileNotFoundError):
            lock.unlink()


def append(ledger: Path, task_id: str, status: str, files: str, summary: str,
           max_entries: int = MAX_ENTRIES) -> list[dict]:
    """Adiciona entrada; devolve as entradas arquivadas (vazio se nao houve overflow).
    Le-modifica-escreve inteiro sob lock para subagentes paralelos."""
    with _lock(ledger):
        return _append_locked(ledger, task_id, status, files, summary, max_entries)


def _append_locked(ledger: Path, task_id: str, status: str, files: str, summary: str,
                   max_entries: int) -> list[dict]:
    entries = _parse(ledger.read_text(encoding="utf-8")) if ledger.exists() else []
    entries.append({"id": _one_line(task_id), "status": _one_line(status),
                    "files": _one_line(files), "summary": _one_line(summary)})
    overflow, entries = entries[:-max_entries], entries[-max_entries:]
    if overflow:
        archive = ledger.with_name("LEDGER_ARCHIVE.jsonl")
        with archive.open("a", encoding="utf-8") as f:
            for e in overflow:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
    ledger.parent.mkdir(parents=True, exist_ok=True)
    tmp = ledger.with_name("LEDGER.md.tmp")
    tmp.write_text(_render(entries), encoding="utf-8")
    os.replace(tmp, ledger)  # atomico: leitores nunca veem arquivo pela metade
    return overflow
