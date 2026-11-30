"""Leitura do .jig/config.toml de um projeto, com os valores padrão.

Modelos por papel: `[modelos.tech_lead]`, `[modelos.advisor]`, `[modelos.developer]`,
`[modelos.auditor]`, cada um com `provider`, `model` e, opcionalmente, `fallback_provider` e
`fallback_model`. O formato antigo (`[modelos]` com `trabalho` e `advisor` como texto) é
convertido em memória, sem reescrever o arquivo.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

PROVEDORES = ("anthropic", "openrouter", "google", "databricks")
FALLBACK_PADRAO = ("google", "gemini-3.8-flash")

PADRAO = {
    "projeto": {"nome": "", "branch_principal": "main", "github": ""},
    "partes": [],
    "quota": {"teto_semanal": 0.6, "janela": ""},
    "execucao": {
        # Modo de permissão das sessões do Claude. As regras do Jig (guarda.py) valem em qualquer modo.
        "permissao": "bypassPermissions",
        "rodadas": 3,
    },
    # Avisos no desktop (veja notificacao.py). Eventos: pr, estacionado, quota, fim.
    # `persistente`: eventos que ficam na tela até o clique (ou true/false para todos).
    "notificacao": {"desktop": True, "eventos": ["pr", "estacionado", "quota", "fim", "troca"], "persistente": ["pr", "estacionado"]},
    # Modelo usado quando um papel troca para um harness que não é o dele nem o do fallback.
    # [harness.claude-code] modelo = "claude-sonnet-5-5"
    # [harness.opencode] provider = "openrouter" (o id no OpenCode), modelo = "..."
    "harness": {"claude-code": {"modelo": ""}, "opencode": {"provider": "", "modelo": ""}},
}

# papel (como aparece no código) → seção no config.toml
SECOES_PAPEL = {"tech-lead": "tech_lead", "advisor": "advisor", "developer": "developer", "auditor": "auditor"}


@dataclass(frozen=True)
class ModeloPapel:
    provider: str
    model: str
    fallback_provider: str = ""
    fallback_model: str = ""

    @property
    def tem_fallback(self) -> bool:
        return bool(self.fallback_provider and self.fallback_model)


def _padrao_modelos(trabalho: str = "", advisor: str = "opus") -> dict:
    fp, fm = FALLBACK_PADRAO
    base = {"provider": "anthropic", "fallback_provider": fp, "fallback_model": fm}
    return {
        "tech_lead": {**base, "model": trabalho},
        "advisor": {**base, "model": advisor},
        "developer": {**base, "model": trabalho},
        "auditor": {**base, "model": trabalho},
    }


def _modelos(dados: dict) -> dict:
    bruto = dados.get("modelos")
    if not isinstance(bruto, dict):
        return _padrao_modelos()
    novos = {k: v for k, v in bruto.items() if isinstance(v, dict)}
    if not novos:  # formato antigo: só textos
        return _padrao_modelos(str(bruto.get("trabalho") or ""), str(bruto.get("advisor") or "opus"))
    final = _padrao_modelos()
    for secao, valor in novos.items():
        if secao in final:
            mistura = {**final[secao], **valor}
            if "fallback_provider" not in valor and "fallback_model" not in valor and valor.get("provider", "anthropic") != "anthropic":
                mistura["fallback_provider"] = mistura["fallback_model"] = ""  # fallback padrão só vale para o Claude
            final[secao] = mistura
    return final


def carregar(raiz: Path) -> dict:
    caminho = raiz / ".jig" / "config.toml"
    dados = tomllib.loads(caminho.read_text(encoding="utf-8-sig"))
    final: dict = {}
    for secao, padrao in PADRAO.items():
        valor = dados.get(secao, padrao)
        if isinstance(padrao, dict) and isinstance(valor, dict):
            final[secao] = {**padrao, **valor}
        else:
            final[secao] = valor
    final["modelos"] = _modelos(dados)
    harness = dados.get("harness") if isinstance(dados.get("harness"), dict) else {}
    final["harness"] = {nome: {**padrao, **(harness.get(nome) or {})} for nome, padrao in PADRAO["harness"].items()}
    if isinstance(dados.get("skills"), dict):  # skills por papel (jig.skills); sem a seção, todas as do projeto
        final["skills"] = dados["skills"]
    return final


def modelo_do_papel(cfg: dict, papel: str) -> ModeloPapel:
    secao = SECOES_PAPEL.get(papel, papel)
    m = (cfg.get("modelos") or {}).get(secao) or _padrao_modelos()[secao]
    return ModeloPapel(
        provider=str(m.get("provider") or "anthropic"),
        model=str(m.get("model") or ""),
        fallback_provider=str(m.get("fallback_provider") or ""),
        fallback_model=str(m.get("fallback_model") or ""),
    )


def precisa_opencode(cfg: dict) -> bool:
    """Algum papel usa (ou pode cair para) um provedor que roda no OpenCode."""
    for papel in SECOES_PAPEL:
        m = modelo_do_papel(cfg, papel)
        if m.provider != "anthropic" or (m.tem_fallback and m.fallback_provider != "anthropic"):
            return True
    return False


def alvo_no_harness(cfg: dict, papel: str, harness: str) -> tuple[str, str] | None:
    """(provider, modelo) do papel num harness: o fallback do papel, se for daquele harness; senão o
    próprio modelo do papel, se for; senão `[harness.<nome>]` do config. None se não houver como."""
    from jig.runtime.base import CLAUDE_CODE, harness_de

    m = modelo_do_papel(cfg, papel)
    if m.tem_fallback and harness_de(m.fallback_provider) == harness:
        return m.fallback_provider, m.fallback_model
    if harness_de(m.provider) == harness:
        return m.provider, m.model
    h = (cfg.get("harness") or {}).get(harness) or {}
    if harness == CLAUDE_CODE:
        return "anthropic", str(h.get("modelo") or "")
    provider, modelo = str(h.get("provider") or ""), str(h.get("modelo") or "")
    return (provider, modelo) if provider and modelo else None
