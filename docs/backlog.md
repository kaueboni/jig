# Backlog do Jig

O que já foi conversado e ficou para depois. Cada item diz o que é, por que importa e como pensamos em fazer.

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

## Ajuda mostrando `jig`

Rodando pelo `jig.cmd` (Windows com `.exe` bloqueado), a ajuda diz `Usage: python -m jig`. Fixar o nome do programa
em `jig`.

## `jig instalar-atalhos`

No Windows com `.exe` bloqueado, o próprio Jig cria o `jig.cmd` (PowerShell/cmd) e o `jig` (Git Bash) que chamam
`python -m jig`, e apaga o `jig.exe`. Hoje é manual (passo a passo fora do repositório).

## `jig mcp`

Estava no handoff e não foi feito: expor o Jig como servidor MCP (listar PRDs, ver pendências, responder, rodar turno),
para outros agentes e apps conversarem com ele.

## Testes que faltam

Nunca rodou de ponta a ponta: no Windows, com o Claude Code e o OpenCode de verdade, e com o processo destacado do
`jig painel` (que só foi testado no Linux). O projeto de teste é o
[conciliacao-recebiveis](https://github.com/kaueboni/conciliacao-recebiveis).
