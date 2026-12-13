"""Medidor de tokens: volume bruto + custo normalizado (unidades de input = 1.0).

Pesos tipicos da Anthropic; ajuste PRICE_WEIGHTS conforme o provedor/modelo.
Registro append-only em .agent/metrics.jsonl.
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path

PRICE_WEIGHTS = {
    "input_uncached": 1.0,
    "cache_creation": 1.25,  # criar cache custa mais que input normal
    "cache_read": 0.10,
    "output": 5.0,
}


_ENC = None  # cache do encoder; False = indisponivel


def count_tokens(text: str) -> int:
    """tiktoken cl100k (aproximacao p/ Claude). Se o vocabulario nao puder ser baixado
    (offline), cai em len/3: codigo e logs tem muita pontuacao, len/4 subestima."""
    global _ENC
    if _ENC is None:
        try:
            import tiktoken

            _ENC = tiktoken.get_encoding("cl100k_base")
        except Exception:
            _ENC = False
    if _ENC:
        return len(_ENC.encode(text, disallowed_special=()))
    return (len(text) + 2) // 3


@dataclass(frozen=True)
class Usage:
    input_uncached: int = 0
    cache_creation: int = 0
    cache_read: int = 0
    output: int = 0

    @classmethod
    def from_anthropic(cls, usage: dict) -> "Usage":
        """Le o bloco `usage` da API da Anthropic."""
        return cls(
            input_uncached=int(usage.get("input_tokens", 0)),
            cache_creation=int(usage.get("cache_creation_input_tokens", 0)),
            cache_read=int(usage.get("cache_read_input_tokens", 0)),
            output=int(usage.get("output_tokens", 0)),
        )

    @property
    def volume(self) -> int:
        return self.input_uncached + self.cache_creation + self.cache_read + self.output

    @property
    def cost_units(self) -> float:
        return (
            self.input_uncached * PRICE_WEIGHTS["input_uncached"]
            + self.cache_creation * PRICE_WEIGHTS["cache_creation"]
            + self.cache_read * PRICE_WEIGHTS["cache_read"]
            + self.output * PRICE_WEIGHTS["output"]
        )


def record(path: Path, op: str, usage: Usage, baseline: Usage | None = None) -> dict:
    """Anexa uma linha JSON. `baseline` = o que teria sido gasto sem otimizacao."""
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "op": op, **asdict(usage),
           "volume": usage.volume, "cost_units": round(usage.cost_units, 3)}
    if baseline is not None:
        row["baseline_volume"] = baseline.volume
        row["baseline_cost_units"] = round(baseline.cost_units, 3)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def record_event(path: Path, op: str, **extra) -> dict:
    """Evento sem tokens (ex.: bloqueio do guardiao). Uma unica escrita em modo append."""
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "op": op, **extra}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def category(op: str) -> str:
    head = op.split(":")[0].strip()
    if head in ("run", "mcp"):
        return "te_run"
    if head in ("skeleton", "read_lines"):
        return head
    if head.startswith("filter"):
        return "filter"
    return "other"


def report(path: Path, since: str | None = None) -> dict:
    """Agrega metrics.jsonl (economia so conta linhas com baseline).

    `since`: prefixo/data ISO ('2026-11-04' ou '2026-11-04T10:00') para fechar o dia/tarefa.
    """
    total = {"ops": 0, "cost_units": 0.0, "baseline_cost_units": 0.0,
             "volume": 0, "baseline_volume": 0}
    cats: dict[str, dict] = {}
    blocks: dict[str, int] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            if since and r.get("ts", "") < since:
                continue
            if r.get("op") == "guard-block":
                blocks[r.get("kind", "?")] = blocks.get(r.get("kind", "?"), 0) + 1
                continue
            if "baseline_cost_units" not in r:
                continue
            c = cats.setdefault(category(r["op"]), {"ops": 0, "volume": 0, "baseline_volume": 0})
            c["ops"] += 1
            c["volume"] += r["volume"]
            c["baseline_volume"] += r["baseline_volume"]
            total["ops"] += 1
            total["cost_units"] += r["cost_units"]
            total["baseline_cost_units"] += r["baseline_cost_units"]
            total["volume"] += r["volume"]
            total["baseline_volume"] += r["baseline_volume"]
    b = total["baseline_cost_units"]
    total["savings_pct"] = round(100 * (1 - total["cost_units"] / b), 1) if b else 0.0
    for c in cats.values():
        c["tokens_avoided"] = c["baseline_volume"] - c["volume"]
    return {**total, "by_category": cats, "guard_blocks": blocks}

