"""Servidor MCP (stdio) expondo run_filtered_command, ledger_append e get_token_report."""
from __future__ import annotations

import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import ledger, runner, skeleton, telemetry

AGENT_DIR = Path(os.environ.get("TE_AGENT_DIR", ".agent"))
ROOT = Path(os.environ.get("TE_ROOT", "."))
mcp = MCPServer("token-economy")


@mcp.tool()
def run_filtered_command(command: str, timeout_s: float = runner.DEFAULT_TIMEOUT) -> str:
    """Roda build/teste/linter (stdin fechado, CI=true) e devolve so erros ou confirmacao."""
    out, _ = runner.run(command, AGENT_DIR, op="mcp", cwd=ROOT, timeout=timeout_s)
    return out


@mcp.tool()
def read_skeleton(file_path: str) -> str:
    """Assinaturas/classes/imports de um arquivo de codigo, corpos longos omitidos com
    intervalo de linhas. Use ANTES de ler o arquivo inteiro."""
    try:
        return skeleton.read_skeleton(file_path, ROOT, AGENT_DIR)
    except skeleton.SkeletonError as e:
        return f"erro: {e}"


@mcp.tool()
def read_lines(file_path: str, start_line: int, end_line: int) -> str:
    """Le o intervalo [start_line, end_line] (1-based, max 400 linhas) com numeracao."""
    try:
        return skeleton.read_lines(file_path, start_line, end_line, ROOT, AGENT_DIR)
    except skeleton.SkeletonError as e:
        return f"erro: {e}"


@mcp.tool()
def ledger_append(task_id: str, status: str, files: str, summary: str) -> str:
    """Registra tarefa concluida no LEDGER.md (janela de 15 entradas)."""
    moved = ledger.append(AGENT_DIR / "LEDGER.md", task_id, status, files, summary)
    return f"ok; arquivadas: {len(moved)}"


@mcp.tool()
def get_token_report() -> str:
    """Economia agregada (so operacoes com baseline)."""
    return "\n".join(f"{k}: {v}" for k, v in telemetry.report(AGENT_DIR / "metrics.jsonl").items())


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
