# Backlog do Jig

O que já foi conversado e ficou para depois. Cada item diz o que é, por que importa e como pensamos em fazer.

## Skills por papel no config

Hoje todo agente enxerga todas as skills do projeto: no Claude Code, por `setting_sources=["project"]`; no OpenCode, por
permissão que libera as skills de `.claude/skills`, `.opencode/skills` e `.agents/skills`. Queremos escolher, no
`config.toml`, quais skills cada papel pode usar, para economizar contexto e manter cada agente no seu papel.

```toml
[skills]
tech_lead = ["arquitetura", "quebrar-tarefas"]
advisor   = []                 # nenhuma
developer = ["*"]              # todas as do projeto
auditor   = ["revisao-seguranca"]
```

- Sem a seção, ou sem o papel nela, continua como hoje (todas as do projeto).
- OpenCode: filtra as regras de permissão `skill` da sessão por papel (restrição forte).
- Claude Code: o Agent SDK não tem lista de skills permitidas; bloquear no hook `PreToolUse` que já guarda as sessões
  (a skill fora da lista é recusada e aparece como "recusado" no log). O agente ainda vê a descrição de todas; a camada
  de processo do prompt passa a dizer quais ele pode usar. Esconder de verdade exigiria uma `.claude/` montada por
  sessão: mais frágil, só se o bloqueio não bastar.
- `jig doctor` avisa nome de skill que não existe no projeto.
- Painel: a tela de Agentes mostra as skills de cada papel.

## Raciocínio bruto dos agentes, recolhido

A fala dos agentes e o motivo das reprovações já aparecem no painel. Falta o raciocínio bruto: o pensamento estendido do
Claude (`ThinkingBlock`) e as partes `reasoning` do OpenCode, que hoje são descartados.

- Mostrar como "pensando…", fechado por padrão, aberto com um clique.
- Guardar só um trecho (o fim) de cada bloco, para o log do dia não crescer demais.
- Nem sempre vem: depende do modelo e de o pensamento estendido estar ligado. Sem ele, não mostrar nada.

## Provedor por modelo nos Tokens

O painel mostra o provedor de cada harness lendo o config ("OpenCode · OpenRouter"). Com dois provedores no mesmo
harness (ex.: OpenRouter e Google no OpenCode), o grupo lista os dois sem dizer qual modelo veio de qual. Gravar o
provedor no evento `sessao_fim` e mostrar `harness · provedor · modelo` em cada linha.

## Atalhos com a tecla certa em cada sistema

Os rótulos do painel mostram ⌘K e ⌘↵ em qualquer sistema. O atalho já funciona com Ctrl no Windows e no Linux, mas o
rótulo confunde. Mostrar "Ctrl K" e "Ctrl ↵" fora do Mac.

## `jig mcp`

Estava no handoff e não foi feito: expor o Jig como servidor MCP (listar PRDs, ver pendências, responder, rodar turno),
para outros agentes e apps conversarem com ele.

## Testes que faltam

Nunca rodou de ponta a ponta: no Windows, com o Claude Code e o OpenCode de verdade, e com o processo destacado do
`jig painel` (que só foi testado no Linux). O projeto de teste é o
[conciliacao-recebiveis](https://github.com/kaueboni/conciliacao-recebiveis).
