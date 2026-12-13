---
name: token-economy
description: Firewall determinístico de economia de tokens e proteção de contexto. Use obrigatoriamente em qualquer tarefa de desenvolvimento, build, teste, inspeção de código e governança para preservar a cota do modelo.
---

# Token Economy Guard

Esta skill intercepta execuções ruidosas e leituras massivas de código para economizar tokens de entrada e saída.

> Requer o CLI `te` e o servidor MCP `te-mcp` instalados (veja `INSTALL.md` no repositório).
> Se `te` não estiver disponível, avise o usuário em vez de contornar as regras.

## Regras Operacionais Obrigatórias

1. **PROIBIDO BASH PURO PARA BUILDS E TESTES:**
   - Nunca execute ferramentas ruidosas (`pytest`, `npm test`, `next build`, `cargo test`, `tsc`, `lint`) diretamente.
   - Sempre use a tool MCP `run_filtered_command(command="...")` ou o CLI `te run "<comando>"`.
   - Se o comando retornar `exit 0`, aceite o sumário e não tente rodar novamente. Se retornar erro, foque apenas nas linhas filtradas e no trecho delimitado.

2. **PROIBIDO LEITURA DE ARQUIVO BRUTO (>200 LINHAS):**
   - Nunca use leituras integrais em código sem necessidade.
   - Sempre faça a triagem estrutural chamando a tool MCP `read_skeleton(file_path="...")` ou `te skeleton <arquivo>`.
   - Após localizar a linha exata no esqueleto, inspecione apenas o miolo chamando `read_lines(file_path="...", start_line=X, end_line=Y)` ou `Read` com `offset` e `limit` restritos a 400 linhas.
   - Para EDITAR um arquivo, faça antes um `Read` com `offset`/`limit` no trecho (a tool Edit exige Read prévio; `read_lines` não conta).

3. **FECHAMENTO NO LEDGER (projetos com `.agent/`):**
   - Ao concluir qualquer micro-tarefa, subagente ou refatoração, registre o status chamando a tool MCP `ledger_append(task_id="...", status="OK|FAIL", files="...", summary="...")` ou via CLI `te ledger --id <ID> --status <S> --files <arquivos> --summary "<1 linha>"`.
   - Mantenha o resumo em uma única linha factual. Consulte `.agent/LEDGER.md` em vez de reler o histórico.

4. **TELEMETRIA:**
   - Ao final da sessão ou entrega, consulte o relatório de tokens economizados via `get_token_report()` ou `te report`.
