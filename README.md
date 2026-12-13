# Token Economy

Firewall determinístico de economia de tokens para o **Claude Code** (e outros agentes compatíveis com skills/MCP).
Ele impede que o agente gaste contexto com saída de build/teste e leitura integral de arquivos grandes,
e mede quanto foi economizado — tudo **100% local**, sem chamadas de rede ou modelos externos.

## Instalação rápida

Mande este link para o seu agente de IA e peça: *"instale esta skill seguindo o INSTALL.md"*.

Ou faça você mesmo:

```bash
uv tool install git+https://github.com/andrefonn/token-economy
```

e no Claude Code:

```
/plugin marketplace add andrefonn/token-economy
/plugin install token-economy@token-economy
```

Detalhes, instalação manual e desinstalação: [INSTALL.md](INSTALL.md).

## O que vem no pacote

| Peça | O que faz |
|---|---|
| **Skill** `token-economy` | Ensina o agente a usar `te run`, `read_skeleton`/`read_lines` e o ledger. |
| **Hook** `te guard` (PreToolUse) | Bloqueia `pytest`, `jest`, `tsc`, `eslint`, `npm/pnpm/yarn test\|build\|lint`, `cargo test\|build`, `gradle` etc. rodados direto no shell, e `Read` sem intervalo em arquivos de código com mais de 200 linhas. |
| **CLI** `te` | `te run "<cmd>"` roda o comando e devolve só os erros (ou `[OK - exit 0]`); `te skeleton`, `te lines`, `te filter`, `te ledger`, `te report`. |
| **Servidor MCP** `te-mcp` | Tools `run_filtered_command`, `read_skeleton`, `read_lines`, `ledger_append`, `get_token_report`. |

### Exemplo (saída ilustrativa)

```text
$ te run "pytest -q"
[OK - exit 0 | 4821 tokens suprimidos] Comando concluído sem erros.
ultima linha: 212 passed in 9.31s
```

## Segurança e privacidade

- **Sem rede:** nada é enviado para fora da máquina. A contagem de tokens usa `tiktoken` localmente.
- **Dados locais:** ledger e telemetria ficam em `.agent/` no diretório do projeto (`LEDGER.md`, `metrics.jsonl`).
  Adicione `.agent/` ao `.gitignore` dos seus projetos se não quiser versioná-los.
- **Execução de comandos:** `te run` / `run_filtered_command` executam no shell exatamente o comando que o agente
  já executaria (stdin fechado, `CI=true`, timeout padrão de 120 s). Não aumentam as permissões do agente;
  as regras de permissão do Claude Code continuam valendo.
- **Leitura confinada:** `read_skeleton`/`read_lines` recusam caminhos fora de `TE_ROOT`.
- **Hook fail-open:** se o JSON de entrada do hook for inválido, ele libera a chamada em vez de travar o agente.
- Revise o código antes de instalar — são ~1.000 linhas de Python em `src/token_economy/`.

Vulnerabilidades: abra uma *security advisory* privada em
[Security → Report a vulnerability](https://github.com/andrefonn/token-economy/security/advisories/new).

## Configuração

| Variável | Padrão | Uso |
|---|---|---|
| `TE_ROOT` | diretório atual | Raiz usada por `read_skeleton`/`read_lines` e pelo `run_filtered_command`. |
| `TE_AGENT_DIR` | `.agent` | Onde ficam `LEDGER.md` e `metrics.jsonl`. |

## Desenvolvimento

```bash
uv sync
te run "uv run pytest -q"
```

## Licença

[MIT](LICENSE)
