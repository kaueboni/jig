"""Troca de harness de um papel num PRD, sempre com handoff.

- **Automática** (executor.py): quando uma sessão falha por erro do harness (sobrecarga, 429, 5xx,
  credencial, harness indisponível) depois das novas tentativas, o papel passa para o outro harness
  configurado até o fim do PRD.
- **Manual**: `jig trocar PRD-003 --para opencode [--papel developer]` ou `POST /api/trocar`. Se o
  PRD estiver rodando, a troca vale a partir da próxima sessão daquele papel (nunca interrompe): o
  pedido fica em `.jig/estado/<PRD>-troca.json` e o executor aplica antes da sessão seguinte. Se o
  PRD ainda não rodou, só troca o harness, sem handoff.

A troca fica em `estado.harness_override = {papel: harness}` e é limpa quando o PRD termina.
Modelo depois da troca: o fallback do papel, se for daquele harness; senão `[harness.<nome>]
modelo` no `.jig/config.toml`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from jig import config, handoff as handoffmod, prd as prdmod
from jig.estado import EstadoPrd
from jig.runtime.base import HARNESSES, PAPEIS, harness_de

NOMES = handoffmod.NOMES_HARNESS


class TrocaInvalida(ValueError):
    pass


def arquivo_pedidos(raiz: Path, prd_id: str) -> Path:
    return raiz / ".jig" / "estado" / f"{prd_id}-troca.json"


def harness_atual(cfg: dict, estado: EstadoPrd, papel: str) -> str:
    """O harness em que o papel roda neste PRD: a troca, se houver; senão o do modelo do papel."""
    return (estado.harness_override or {}).get(papel) or harness_de(config.modelo_do_papel(cfg, papel).provider)


def ja_rodou(estado: EstadoPrd) -> bool:
    return bool(estado.sessoes or estado.feitas or estado.fase != "spec" or estado.resumos)


def pendentes(raiz: Path, prd_id: str, consumir: bool = True) -> list[dict]:
    c = arquivo_pedidos(raiz, prd_id)
    try:
        dados = json.loads(c.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if consumir:
        c.unlink(missing_ok=True)
    return dados if isinstance(dados, list) else []


def _validar(cfg: dict, papel: str, para: str) -> None:
    if papel not in PAPEIS:
        raise TrocaInvalida(f"papel inválido: {papel} (use {', '.join(PAPEIS)})")
    if para not in HARNESSES:
        raise TrocaInvalida(f"harness inválido: {para} (use {' ou '.join(HARNESSES)})")
    if config.alvo_no_harness(cfg, papel, para) is None:
        raise TrocaInvalida(
            f"não sei que modelo usar no {NOMES[para]} para o {papel}: configure `fallback_provider`/`fallback_model` "
            f"do papel ou `[harness.{para}] provider` e `modelo` no .jig/config.toml"
        )


def pedir(local, papel: str, para: str, registro: Callable | None = None, rodando: bool | None = None) -> dict:
    """Troca manual. Devolve {"situacao": "aplicada" | "pendente" | "igual", "handoff": id ou None, ...}."""
    from jig.trava import trava_ativa

    cfg = config.carregar(local.raiz)
    para = {"claude": "claude-code", "claude code": "claude-code", "oc": "opencode"}.get(para.lower(), para.lower())
    _validar(cfg, papel, para)
    p = prdmod.ler(local.caminho)
    estado = EstadoPrd.carregar(local.raiz, p.id)
    de = harness_atual(cfg, estado, papel)
    if de == para and not pendentes(local.raiz, p.id, consumir=False):
        return {"situacao": "igual", "de": de, "para": para, "handoff": None}
    if rodando is None:
        rodando = p.status == "em-execucao" and trava_ativa() is not None
    if rodando:
        lista = pendentes(local.raiz, p.id, consumir=False) + [{"papel": papel, "para": para, "motivo": f"manual: você trocou para {NOMES[para]}"}]
        c = arquivo_pedidos(local.raiz, p.id)
        c.parent.mkdir(parents=True, exist_ok=True)
        c.write_text(json.dumps(lista, ensure_ascii=False), encoding="utf-8")
        if registro:
            registro(f"troca pedida: {papel} → {NOMES[para]} (vale a partir da próxima sessão)", prd=p.id, papel="você",
                     projeto=local.projeto, tipo="resposta", acao="trocar", alvo=papel)
        return {"situacao": "pendente", "de": de, "para": para, "handoff": None}
    h = aplicar(local.raiz, local.projeto, p.id, papel, de, para, f"manual: você trocou para {NOMES[para]}", estado,
                registro=registro, wt=local.raiz / ".jig" / "worktrees" / p.id, docs=f"docs/jig/{p.id}")
    return {"situacao": "aplicada", "de": de, "para": para, "handoff": h["id"] if h else None}


def aplicar(raiz: Path, projeto: str, prd_id: str, papel: str, de: str, para: str, motivo: str, estado: EstadoPrd,
            registro: Callable | None = None, wt: Path | None = None, docs: str = "") -> dict | None:
    """Grava a troca no estado e, se o PRD já rodou, o handoff. Registra `troca_harness`."""
    estado.harness_override = {**(estado.harness_override or {}), papel: para}
    h = None
    if ja_rodou(estado):
        h = handoffmod.criar(raiz, projeto, prd_id, papel, de, para, motivo, estado, wt if wt and wt.exists() else None, docs)
    estado.salvar(raiz, prd_id)
    if registro:
        registro(
            f"{papel}: {NOMES.get(de, de)} → {NOMES.get(para, para)} ({motivo})" + (f" · handoff {h['id']}" if h else ""),
            prd=prd_id, papel=papel, projeto=projeto, tipo="troca_harness",
            de=de, para=para, motivo=motivo, handoff=h["id"] if h else None,
        )
    return h
