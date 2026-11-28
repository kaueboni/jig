"""Handoff tipado, entregue uma vez: o que o próximo agente precisa saber ao pegar um papel no meio.

Criado quando um papel troca de harness (automático, por erro do harness; ou manual, com
`jig trocar`) e quando uma tarefa interrompida é retomada. Montado pelo Jig, de forma
determinística, a partir do estado e do plano, do `git diff --stat` da worktree (inclusive o que
não foi commitado), das rodadas que falharam, dos blocos RESUMO, das suas respostas e do último
checkpoint. Nunca pelo modelo.

Fica em `~/.jig/projetos/<projeto>/memoria/handoffs/<id>.json`, com teto de ~1.500 tokens (corta
primeiro o mais antigo). É entregue no início da primeira sessão daquele papel naquele PRD (na
seção de memória do prompt) e então marcado `consumido`, com `entregue: {sessao, harness, em}`.
Nunca é injetado de novo.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path

from jig import gitops, memoria
from jig.estado import EstadoPrd

TETO_TOKENS = 1500
NOMES_HARNESS = {"claude-code": "Claude Code", "opencode": "OpenCode"}
_SEGREDO = re.compile(r"(?i)\b(api[_-]?key|secret|token|password|senha)\b\s*[:=]\s*\S+")


def _sem_segredos(texto: str) -> str:
    return _SEGREDO.sub(lambda m: f"{m.group(1)}=[omitido pelo Jig]", texto or "")


def pasta(raiz: Path) -> Path:
    return memoria.pasta(raiz) / "handoffs"


def _caminho(raiz: Path, hid: str) -> Path:
    return pasta(raiz) / f"{hid}.json"


def _gravar(raiz: Path, h: dict) -> None:
    c = _caminho(raiz, h["id"])
    c.parent.mkdir(parents=True, exist_ok=True)
    tmp = c.with_name(c.name + ".tmp")
    tmp.write_text(json.dumps(h, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, c)


def listar(raiz: Path) -> list[dict]:
    """Todos os handoffs do projeto: abertos primeiro, depois os entregues, do mais novo ao mais antigo."""
    saida = []
    for c in pasta(raiz).glob("H*.json"):
        try:
            saida.append(json.loads(c.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue
    return sorted(saida, key=lambda h: (h.get("status") != "aberto", -_numero(h.get("id", "H0"))))


def _numero(hid: str) -> int:
    return int(hid[1:]) if hid[1:].isdigit() else 0


def _proximo_id(raiz: Path) -> str:
    return f"H{max((_numero(c.stem) for c in pasta(raiz).glob('H*.json')), default=0) + 1}"


def aberto(raiz: Path, prd_id: str, papel: str) -> dict | None:
    """O handoff aberto mais antigo daquele papel naquele PRD."""
    abertos = [h for h in listar(raiz) if h.get("status") == "aberto" and h.get("prd") == prd_id and h.get("papel") == papel]
    return min(abertos, key=lambda h: _numero(h["id"])) if abertos else None


def entregar(raiz: Path, h: dict, sessao: str, harness: str) -> dict:
    h = {**h, "status": "consumido", "entregue": {"sessao": sessao, "harness": harness, "em": _agora()}}
    _gravar(raiz, h)
    return h


def descartar_abertos(raiz: Path, prd_id: str) -> None:
    """Quando o PRD termina, um handoff que ninguém recebeu não serve mais."""
    for h in listar(raiz):
        if h.get("status") == "aberto" and h.get("prd") == prd_id:
            _gravar(raiz, {**h, "status": "descartado"})


def _agora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def texto(h: dict) -> str:
    """O handoff como texto para o prompt (seção da memória)."""
    def lista(titulo: str, itens) -> list[str]:
        itens = [i for i in (itens or []) if i]
        return [f"{titulo}:"] + [f"- {i}" for i in itens] if itens else []

    de, para = NOMES_HARNESS.get(h.get("de", ""), h.get("de", "?")), NOMES_HARNESS.get(h.get("para", ""), h.get("para", "?"))
    linhas = [
        f"Handoff {h.get('id')} ({de} → {para}): {h.get('motivo', '')}.",
        f"PRD {h.get('prd')} · {h.get('papel')} · tarefa {h.get('tarefa') or '-'}. Continue de onde parou: "
        "a worktree está como a sessão anterior deixou (inclusive o que não foi commitado); confira os arquivos antes de editar.",
    ]
    linhas += lista("Feito", h.get("feito"))
    linhas += lista("Tentado e falhou", h.get("falhou"))
    if h.get("proximo"):
        linhas.append(f"Próximo passo: {h['proximo']}")
    linhas += lista("Arquivos tocados", h.get("arquivos"))
    if h.get("diff_stat"):
        linhas += ["Diff (resumo):", h["diff_stat"]]
    if h.get("ultimo_checkpoint"):
        linhas.append(f"Último registro antes da troca: {h['ultimo_checkpoint']}")
    linhas += lista("Orientações do dono do projeto", h.get("orientacoes"))
    return "\n".join(linhas)


def _descrever_checkpoint(c: dict) -> str:
    if c.get("tipo") == "ferramenta":
        return f"{c.get('papel', '')} usou {c.get('ferramenta')} em {c.get('alvo') or '?'}".strip()
    if c.get("tipo") == "verificacao":
        return f"verificação da {c.get('tarefa')} (rodada {c.get('rodada')}): {'ok' if c.get('ok') else 'falhou'}"
    if c.get("tipo") == "veredito":
        return f"auditor na {c.get('tarefa')}: {'aprovou' if c.get('ok') else 'reprovou'}"
    return str(c.get("tipo", ""))


def criar(
    raiz: Path,
    projeto: str,
    prd_id: str,
    papel: str,
    de: str,
    para: str,
    motivo: str,
    estado: EstadoPrd,
    wt: Path | None,
    docs: str = "",
    teto: int = TETO_TOKENS,
) -> dict:
    """Monta, corta no teto e grava um handoff aberto. Devolve o handoff."""
    plano = (wt / docs / "plano.md").read_text(encoding="utf-8") if wt and docs and (wt / docs / "plano.md").exists() else ""
    titulos = {m.group(2).upper(): m.group(3).strip() for m in re.finditer(
        r"^\s*-\s*\[( |x|X)\]\s*(T\d+)\s*[:.)\-–—]\s*(.+?)\s*$", plano, re.MULTILINE)}
    tarefa = estado.tarefa_ativa or ("spec" if estado.fase == "spec" else "")
    resumos = [r for r in estado.resumos if r.get("papel") == papel] or estado.resumos

    feito = [f"{t} {titulos.get(t, '')} (aprovada)".replace("  ", " ") for t in estado.feitas]
    feito += [f"{t} pulada por você" for t in estado.puladas]
    feito += [f"{r.get('tarefa')} r{r.get('rodada') or 1}: {r['feito']}" for r in resumos if r.get("feito") and r.get("tarefa") == tarefa]

    falhou = [f"{f['tarefa']} r{f['rodada']}: {f['erro'].splitlines()[0][:200]}" for f in estado.falhas if f.get("tarefa") == tarefa]
    falhou += [f"{r.get('tarefa')} r{r.get('rodada') or 1}: tentou {r['tentado']}" for r in resumos
               if r.get("tentado") and r.get("tarefa") == tarefa and r["tentado"].strip().lower() not in ("nada", "-", "nenhum")]

    proximo = next((r["proximo"] for r in reversed(resumos) if r.get("proximo") and r.get("tarefa") == tarefa), "")
    if not proximo:
        proximo = f"{tarefa} {titulos.get(tarefa, '')}".strip() if tarefa and tarefa != "spec" else "escrever ou corrigir a spec e o plano"

    arquivos, diff_stat = [], ""
    if wt is not None and wt.exists():
        try:
            arquivos = [a for a in gitops.arquivos_alterados(wt) if not (docs and a.startswith(docs))]
            diff_stat = gitops.diff_stat(wt)
        except gitops.ErroGit:
            pass
    for a in memoria.arquivos_tocados(raiz, prd_id, 10, so_editados=True):
        if a not in arquivos:
            arquivos.append(a)
    ultimo = memoria.checkpoints(raiz, prd_id, 1)
    orientacoes = [f"{r.get('alvo')}: {r['texto']}" for r in estado.respostas if r.get("texto")]

    h = {
        "id": _proximo_id(raiz), "projeto": projeto, "prd": prd_id, "tarefa": tarefa, "papel": papel,
        "de": de, "para": para, "motivo": motivo, "criado": _agora(), "status": "aberto", "entregue": None,
        "feito": feito, "falhou": falhou, "proximo": proximo, "arquivos": arquivos,
        "diff_stat": _sem_segredos(diff_stat), "orientacoes": orientacoes,
        "ultimo_checkpoint": _descrever_checkpoint(ultimo[0]) if ultimo else "",
    }
    _cortar(h, teto)
    h["tamanho_tokens"] = memoria.estimar_tokens(texto(h))
    _gravar(raiz, h)
    return h


def _cortar(h: dict, teto: int) -> None:
    """Corta até caber no teto: primeiro o mais antigo de cada lista (a maior primeiro), depois as
    linhas de arquivo do diff (fica a linha de totais); por fim, encurta os textos."""
    def cabe() -> bool:
        return memoria.estimar_tokens(texto(h)) <= teto

    while not cabe():
        listas = [(k, len("".join(h[k]))) for k in ("feito", "falhou", "arquivos", "orientacoes") if len(h[k]) > 1]
        diff = h["diff_stat"].splitlines()
        if listas and (len(diff) <= 2 or max(n for _, n in listas) >= len(h["diff_stat"])):
            maior = max(listas, key=lambda x: x[1])[0]
            h[maior] = h[maior][1:]
        elif len(diff) > 2:
            h["diff_stat"] = "\n".join(diff[1:])
        else:
            break
    if not cabe():
        for k in ("feito", "falhou", "orientacoes", "arquivos"):
            h[k] = [i[:120] for i in h[k]]
        h["proximo"], h["ultimo_checkpoint"] = h["proximo"][:200], ""
        h["diff_stat"] = h["diff_stat"][-200:]
