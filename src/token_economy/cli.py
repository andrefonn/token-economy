"""CLI `te`: filter | ledger | report."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from . import ledger, log_filter, runner, telemetry

AGENT_DIR = Path(".agent")


def runner_default_timeout() -> float:
    return runner.DEFAULT_TIMEOUT


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="te")
    p.add_argument("--agent-dir", type=Path, default=AGENT_DIR)
    sub = p.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("filter", help="le log do stdin ou --file e imprime so os erros")
    f.add_argument("--file", type=Path)
    f.add_argument("--op", default="filter")

    l = sub.add_parser("ledger", help="adiciona entrada ao LEDGER.md")
    l.add_argument("--id", required=True)
    l.add_argument("--status", required=True)
    l.add_argument("--files", required=True)
    l.add_argument("--summary", required=True)

    r = sub.add_parser("run", help="executa comando e imprime so o essencial")
    r.add_argument("--timeout", type=float, default=runner_default_timeout())
    r.add_argument("command", nargs=argparse.REMAINDER)

    sub.add_parser("guard", help="hook PreToolUse: JSON no stdin; exit 2 = bloqueado")
    s = sub.add_parser("skeleton", help="assinaturas do arquivo, sem corpos")
    s.add_argument("file")
    ln = sub.add_parser("lines", help="intervalo de linhas (1-based, inclusivo)")
    ln.add_argument("file")
    ln.add_argument("start", type=int)
    ln.add_argument("end", type=int)

    rp = sub.add_parser("report", help="economia agregada de metrics.jsonl")
    rp.add_argument("--since", help="data/hora ISO, ex.: 2026-11-04 ou 2026-11-04T10:00")
    a = p.parse_args(argv)

    if a.cmd == "guard":
        from . import hook_guard

        # utf-8-sig: o PowerShell 5.1 prefixa BOM ao canalizar texto; sem isso o JSON
        # falhava no parse e o guardiao liberava tudo em silencio (fail-open).
        code, msg, kind = hook_guard.main(
            sys.stdin.buffer.read().decode("utf-8-sig", errors="replace"))
        if msg:
            sys.stderr.buffer.write((msg + "\n").encode("utf-8"))  # evita mojibake no console cp850/1252
            try:  # contabilidade nunca pode derrubar o bloqueio
                agent = Path(os.environ.get("TE_AGENT_DIR", a.agent_dir))
                telemetry.record_event(agent / "metrics.jsonl", "guard-block", kind=kind)
            except OSError:
                pass
        return code
    if a.cmd in ("skeleton", "lines"):
        from . import skeleton

        root = Path(os.environ.get("TE_ROOT", "."))
        try:
            out = skeleton.read_skeleton(a.file, root, a.agent_dir) if a.cmd == "skeleton" \
                else skeleton.read_lines(a.file, a.start, a.end, root, a.agent_dir)
        except skeleton.SkeletonError as e:
            sys.stderr.write(f"erro: {e}\n")
            return 1
        sys.stdout.buffer.write((out + "\n").encode("utf-8"))
        return 0

    if a.cmd == "run":
        cmd = a.command[1:] if a.command[:1] == ["--"] else a.command
        if not cmd:
            p.error("run: comando ausente")
        # `te run "pytest -q"` chega como 1 argumento: ja e a linha de comando pronta.
        # list2cmdline o reembrulharia em aspas e o shell trataria tudo como 1 executavel.
        line = cmd[0] if len(cmd) == 1 else subprocess.list2cmdline(cmd)
        out, rc = runner.run(line, a.agent_dir, timeout=a.timeout)
        sys.stdout.buffer.write((out + "\n").encode("utf-8"))
        return rc

    if a.cmd == "filter":
        raw = a.file.read_text(encoding="utf-8", errors="replace") if a.file \
            else sys.stdin.buffer.read().decode("utf-8", errors="replace")
        out = log_filter.filter_log(raw)
        # baseline = o log bruto entrando como input; resultado = o filtrado
        telemetry.record(a.agent_dir / "metrics.jsonl", a.op,
                         telemetry.Usage(input_uncached=telemetry.count_tokens(out)),
                         telemetry.Usage(input_uncached=telemetry.count_tokens(raw)))
        sys.stdout.buffer.write((out + "\n").encode("utf-8"))
    elif a.cmd == "ledger":
        moved = ledger.append(a.agent_dir / "LEDGER.md", a.id, a.status, a.files, a.summary)
        print(f"ok; arquivadas: {len(moved)}")
    else:
        rep = telemetry.report(a.agent_dir / "metrics.jsonl", a.since)
        labels = {"te_run": "te run / run_filtered_command (filtro de logs)",
                  "filter": "te filter", "skeleton": "read_skeleton", "read_lines": "read_lines",
                  "other": "outros"}
        print(f"Periodo: desde {a.since or 'o inicio'}")
        for key, c in rep["by_category"].items():
            print(f"{labels.get(key, key):<48} ops={c['ops']:<4} bruto={c['baseline_volume']:<7} "
                  f"enviado={c['volume']:<7} evitados={c['tokens_avoided']}")
        print(f"TOTAL: bruto={rep['baseline_volume']} enviado={rep['volume']} "
              f"evitados={rep['baseline_volume'] - rep['volume']} "
              f"economia_custo={rep['savings_pct']}%")
        gb = rep["guard_blocks"]
        print(f"Bloqueios do guardiao: {sum(gb.values())} "
              f"(execucao={gb.get('run', 0)}, leitura={gb.get('read', 0)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
