"""Executa um comando e devolve so o que importa; grava a economia em metrics.jsonl.

Regras de seguranca contra 'agente cego' e contra travamento:
- exit 0 sem erros  -> confirmacao explicita (saida vazia faria o agente reexecutar)
- exit !=0 e filtro vazio (falso negativo da regex) -> ultimas 15 linhas brutas
- stdin=DEVNULL: qualquer prompt interativo ([y/N], npm init) falha na hora
- timeout com kill da ARVORE de processos (shell=True gera neto; matar so o shell
  deixaria o pipe aberto e travaria o communicate)
- env CI=true/NO_COLOR: desliga watch mode e cores na origem
"""
from __future__ import annotations

import os
import signal
import subprocess
from pathlib import Path

from . import log_filter, telemetry

TAIL_LINES = 15
TIMEOUT_TAIL_LINES = 10
DEFAULT_TIMEOUT = 120.0
# Saidas pequenas passam direto: o envelope [OK ...] custaria mais do que a propria saida
# (medido: `pytest -q` verde = 16 tokens brutos vs 35 com envelope).
PASSTHROUGH_TOKENS = 80
CHILD_ENV = {"CI": "true", "FORCE_COLOR": "0", "NO_COLOR": "1"}


def render(raw: str, returncode: int) -> str:
    """Pura (sem I/O) para facilitar teste."""
    cleaned = [l for l in log_filter.clean(raw) if l.strip()]
    if cleaned and telemetry.count_tokens(raw) <= PASSTHROUGH_TOKENS:
        body = "\n".join(cleaned)
        return body if returncode == 0 else f"[exit {returncode}]\n{body}"
    filtered = log_filter.filter_log(raw)
    if returncode == 0:
        if filtered:
            return f"[OK - exit 0] (saida contem padroes de erro/aviso)\n{filtered}"
        last = f"\nultima linha: {cleaned[-1]}" if cleaned else ""
        suppressed = telemetry.count_tokens(raw)
        return f"[OK - exit 0 | {suppressed} tokens suprimidos] Comando concluido sem erros.{last}"
    if filtered:
        return f"[FAIL - exit {returncode}]\n{filtered}"
    tail = "\n".join(cleaned[-TAIL_LINES:])
    return f"[FAIL - exit {returncode} | filtro sem match, ultimas {TAIL_LINES} linhas]\n{tail}"


def _kill_tree(p: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
    else:
        try:
            os.killpg(os.getpgid(p.pid), signal.SIGKILL)
        except ProcessLookupError:
            pass
    p.kill()


def run(command: str, agent_dir: Path, op: str = "run", cwd: Path | None = None,
        timeout: float | None = DEFAULT_TIMEOUT) -> tuple[str, int]:
    # shell=True: o comando vem do proprio agente (aceita `cd x && pytest`).
    kw = {"start_new_session": True} if os.name != "nt" else {}
    proc = subprocess.Popen(command, shell=True, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=cwd,
                            env={**os.environ, **CHILD_ENV}, **kw)
    timed_out = False
    try:
        data, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_tree(proc)
        try:
            data, _ = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            data = b""
    raw = (data or b"").decode("utf-8", errors="replace")
    if timed_out:
        tail = [l for l in log_filter.clean(raw) if l.strip()][-TIMEOUT_TAIL_LINES:]
        out = f"[TIMEOUT após {timeout:g}s]\n" + "\n".join(tail)
        rc = 124
    else:
        rc = proc.returncode
        out = render(raw, rc)
    telemetry.record(agent_dir / "metrics.jsonl", f"{op}: {command[:60]}",
                     telemetry.Usage(input_uncached=telemetry.count_tokens(out)),
                     telemetry.Usage(input_uncached=telemetry.count_tokens(raw)))
    return out, rc
