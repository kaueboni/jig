"""Handoff determinístico: o que o próximo agente precisa saber ao pegar uma tarefa no meio.

Usado quando um papel troca de provedor (quota do Claude → Gemini) ou quando uma tarefa
interrompida é retomada. Montado pelo Jig a partir do git e do estado, nunca pelo modelo.
Salvo em .jig/estado/<PRD>-handoff.md, fora da worktree (não suja o diff nem entra em commit).
"""

from __future__ import annotations

import re
from pathlib import Path

from jig import gitops
from jig.estado import EstadoPrd

LIMITE_DIFF = 12_000
_SEGREDO = re.compile(r"(?im)^([+-].*\b(api[_-]?key|secret|token|password|senha)\b\s*[:=]).*$")


def _sem_segredos(texto: str) -> str:
    return _SEGREDO.sub(r"\1 [omitido pelo Jig]", texto)


def montar(
    prd_id: str,
    branch: str,
    wt: Path,
    estado: EstadoPrd,
    tarefa: tuple[str, str] | None,
    motivo: str,
) -> str:
    status = gitops.status_curto(wt) or "(nenhuma alteração pendente)"
    diff = gitops.diff(wt, limite=LIMITE_DIFF) if status != "(nenhuma alteração pendente)" else ""
    linhas = [
        "## Handoff do Jig",
        "",
        f"Motivo: {motivo}.",
        f"PRD: {prd_id} · branch `{branch}` · worktree `{wt}` · último commit {gitops.sha_atual(wt) or '?'}",
        f"Tarefas concluídas: {', '.join(estado.feitas) or 'nenhuma'}",
    ]
    if tarefa:
        linhas.append(f"Tarefa ativa: {tarefa[0]} — {tarefa[1]} (rodada {estado.rodada_atual})")
    linhas += ["", "Arquivos alterados ou novos na worktree (git status --porcelain):", "```", status, "```"]
    if diff:
        linhas += [
            "",
            "A worktree já contém alterações parciais não commitadas da tentativa anterior; "
            "inspecione os arquivos atuais antes de editar. Resumo do diff:",
            "```diff",
            _sem_segredos(diff),
            "```",
        ]
    if estado.ultimo_retorno:
        linhas += ["", "Último retorno (testes/lint ou parecer):", estado.ultimo_retorno[-4000:]]
    return "\n".join(linhas) + "\n"


def salvar(raiz: Path, prd_id: str, texto: str) -> Path:
    caminho = raiz / ".jig" / "estado" / f"{prd_id}-handoff.md"
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(texto, encoding="utf-8")
    return caminho


def texto(h: dict) -> str:
    """O handoff tipado como texto para o prompt (seção da memória)."""
    def lista(titulo: str, itens) -> list[str]:
        itens = [i for i in (itens or []) if i]
        return [f"{titulo}:"] + [f"- {i}" for i in itens] if itens else []

    linhas = [
        f"Handoff {h.get('id')} ({h.get('de', '?')} → {h.get('para', '?')}): {h.get('motivo', '')}.",
        f"PRD {h.get('prd')} · {h.get('papel')} · tarefa {h.get('tarefa') or '-'}. Continue de onde parou; "
        "a worktree está como a sessão anterior deixou (inclusive o que não foi commitado).",
    ]
    linhas += lista("Feito", h.get("feito"))
    linhas += lista("Tentado e falhou", h.get("falhou"))
    if h.get("proximo"):
        linhas.append(f"Próximo passo: {h['proximo']}")
    linhas += lista("Arquivos tocados", h.get("arquivos"))
    if h.get("diff_stat"):
        linhas += ["Diff (resumo):", h["diff_stat"]]
    linhas += lista("Orientações do dono do projeto", h.get("orientacoes"))
    return "\n".join(linhas)
