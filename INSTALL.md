# Instalação — instruções para o agente de IA

> Se você é um agente (Claude Code ou similar) e o usuário pediu para instalar esta skill,
> siga os passos abaixo **na ordem**. Mostre ao usuário cada comando antes de executar,
> **nunca sobrescreva** arquivos de configuração existentes (faça merge) e pare se algo falhar.

Repositório: `https://github.com/andrefonn/token-economy`

## Pré-requisitos

- Python 3.11+ e [`uv`](https://docs.astral.sh/uv/) instalados (`uv --version`).
  Se `uv` não existir, peça ao usuário para instalá-lo pela documentação oficial — não baixe scripts de outras fontes.

## Passo 1 — Instalar o CLI `te` e o servidor `te-mcp`

```bash
uv tool install git+https://github.com/andrefonn/token-economy
```

Verifique: `te --help` deve listar `filter, ledger, run, guard, skeleton, lines, report`.
(Se `te` não for encontrado, rode `uv tool update-shell` e abra um novo terminal.)

## Passo 2 — Escolha UMA forma de instalar a skill + hook + MCP

### Opção A (recomendada): plugin do Claude Code

Dentro do Claude Code:

```
/plugin marketplace add andrefonn/token-economy
/plugin install token-economy@token-economy
```

O plugin registra automaticamente a skill, o hook `te guard` e o servidor MCP `te-mcp`.
Reinicie a sessão do Claude Code. Pronto — pule para "Verificação".

### Opção B: instalação manual

1. **Skill** — copie a pasta `skills/token-economy/` deste repositório para `~/.claude/skills/token-economy/`
   (no Windows: `%USERPROFILE%\.claude\skills\token-economy\`). Se já existir, pergunte antes de substituir.
2. **Servidor MCP**:
   ```bash
   claude mcp add --scope user token-economy -- te-mcp
   ```
3. **Hook guardião** — em `~/.claude/settings.json`, **acrescente** (merge, sem apagar hooks existentes)
   esta entrada em `hooks.PreToolUse`:
   ```json
   {
     "matcher": "Bash|PowerShell|Read",
     "hooks": [{ "type": "command", "command": "te guard" }]
   }
   ```
   Se o arquivo não existir, crie-o com `{ "hooks": { "PreToolUse": [ <entrada acima> ] } }`.
4. Reinicie a sessão do Claude Code.

## Verificação

```bash
te run "python --version"     # deve imprimir a versão do Python
te report                     # deve imprimir o relatório (vazio no início)
```

No Claude Code, `/mcp` deve listar `token-economy` conectado, e um `pytest` direto no shell
deve ser bloqueado com a mensagem `[BLOQUEADO PELO GUARDIÃO DE TOKENS]`.

## Desinstalar

```bash
uv tool uninstall token-economy
```

Depois remova o plugin (`/plugin uninstall token-economy`) **ou**, na instalação manual:
`claude mcp remove --scope user token-economy`, apague `~/.claude/skills/token-economy/`
e retire a entrada `te guard` de `~/.claude/settings.json`.
