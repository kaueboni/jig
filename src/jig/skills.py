"""Skills do projeto e quais cada papel pode usar.

As skills vêm das pastas do projeto (`.claude/skills`, `.opencode/skills`, `.agents/skills`); as globais do
usuário nunca entram. No `config.toml`, a seção `[skills]` diz quais cada papel usa:

    [skills]
    tech_lead = ["arquitetura"]
    advisor   = []          # nenhuma
    developer = ["*"]       # todas as do projeto

Papel fora da seção (ou sem a seção) usa todas as do projeto, como antes.
"""

from __future__ import annotations

from pathlib import Path

PASTAS = (".claude/skills", ".opencode/skills", ".agents/skills")
TODAS = "*"


def do_projeto(raiz: Path) -> list[str]:
    """Nomes das skills do projeto (o `name:` do SKILL.md, ou o nome da pasta/arquivo)."""
    nomes = []
    for pasta in PASTAS:
        base = raiz / pasta
        if not base.is_dir():
            continue
        for item in sorted(base.iterdir()):
            if item.is_dir() and (item / "SKILL.md").exists():
                nomes.append(_nome(item / "SKILL.md") or item.name)
            elif item.suffix == ".md":
                nomes.append(_nome(item) or item.stem)
    return sorted(set(nomes))


def _nome(arquivo: Path) -> str | None:
    try:
        texto = arquivo.read_text(encoding="utf-8-sig")
    except OSError:
        return None
    if texto.startswith("---"):
        for linha in texto.split("---", 2)[1].splitlines():
            if linha.strip().startswith("name:"):
                return linha.split(":", 1)[1].strip().strip("'\"") or None
    return None


def do_config(cfg: dict, papel: str) -> list[str] | None:
    """O que o config pede para o papel: None = sem restrição (todas); lista = só essas."""
    from jig.config import SECOES_PAPEL

    secao = cfg.get("skills")
    if not isinstance(secao, dict):
        return None
    valor = secao.get(SECOES_PAPEL.get(papel, papel), secao.get(papel))
    if valor is None:
        return None
    if isinstance(valor, str):
        valor = [valor]
    if not isinstance(valor, list):
        return None
    nomes = [str(v).strip().lstrip("/") for v in valor if str(v).strip()]
    return None if TODAS in nomes else nomes


def permitidas(cfg: dict, papel: str, raiz: Path) -> list[str] | None:
    """Skills que o papel pode usar neste projeto: None = todas; lista (talvez vazia) = só essas,
    das que existem no projeto."""
    pedidas = do_config(cfg, papel)
    if pedidas is None:
        return None
    existentes = set(do_projeto(raiz))
    return [n for n in pedidas if n in existentes]


def desconhecidas(cfg: dict, raiz: Path) -> dict[str, list[str]]:
    """Papel → nomes do `[skills]` que não existem no projeto (erro de digitação, skill apagada)."""
    from jig.config import SECOES_PAPEL

    existentes = set(do_projeto(raiz))
    saida = {}
    for papel, secao in SECOES_PAPEL.items():
        faltam = [n for n in (do_config(cfg, papel) or []) if n not in existentes]
        if faltam:
            saida[secao] = faltam
    return saida


def liberada(nome: str, lista: list[str] | None) -> bool:
    return lista is None or (nome or "").strip().lstrip("/") in lista


def para_prompt(lista: list[str] | None) -> str:
    """A linha da camada de processo; vazia quando não há restrição."""
    if lista is None:
        return ""
    if not lista:
        return "Não use skills neste papel."
    return "Skills liberadas para você: " + ", ".join(lista) + ". Não use outras (são recusadas)."


def rotulo(lista: list[str] | None) -> str:
    """Para o painel e o terminal."""
    if lista is None:
        return "todas do projeto"
    return ", ".join(lista) if lista else "nenhuma"
