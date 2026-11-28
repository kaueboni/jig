"""Onde mora o que é seu e não do repositório: `~/.jig/projetos/<projeto>/`.

Memória, instruções por projeto e regras do projeto ficam fora do repositório: sobrevivem a
`git clean` e a clonar de novo, valem para todos os clones do mesmo repositório e nunca vão para
um commit por acidente. O `<projeto>` vem do remote `origin` (`github.com/voce/loja` →
`github.com-voce-loja`), com o nome da pasta como reserva.
"""

from __future__ import annotations

import re
import subprocess
from functools import lru_cache
from pathlib import Path

from jig.registro import home_jig


def id_do_remote(url: str) -> str | None:
    """`https://github.com/voce/loja.git` e `git@github.com:voce/loja.git` → `github.com-voce-loja`."""
    url = (url or "").strip()
    if not url:
        return None
    m = re.match(r"^[\w.+-]+@([^:/]+):(.+)$", url)  # scp: git@host:dono/repo
    if m:
        host, caminho = m.groups()
    else:
        m = re.match(r"^[a-z][\w+.-]*://(?:[^@/]+@)?([^/:]+)(?::\d+)?/(.+)$", url, re.IGNORECASE)
        if not m:
            return None
        host, caminho = m.groups()
    caminho = re.sub(r"\.git/?$", "", caminho.strip("/"))
    partes = [host.lower()] + [p for p in caminho.split("/") if p]
    return _limpar("-".join(partes)) if len(partes) > 1 else None


def _limpar(texto: str) -> str:
    return re.sub(r"[^\w.-]+", "-", texto).strip("-.") or "projeto"


@lru_cache(maxsize=64)
def _id_cache(raiz: str) -> str:
    try:
        url = subprocess.run(
            ["git", "-C", raiz, "remote", "get-url", "origin"], capture_output=True, text=True, timeout=10
        ).stdout
    except (OSError, subprocess.SubprocessError):
        url = ""
    return id_do_remote(url) or _limpar(Path(raiz).name)


def id_projeto(raiz: Path) -> str:
    return _id_cache(str(Path(raiz).resolve()))


def pasta_projeto(raiz: Path) -> Path:
    """`~/.jig/projetos/<projeto>/` (não cria)."""
    return home_jig() / "projetos" / id_projeto(raiz)


def instrucoes_globais(papel: str) -> Path:
    return home_jig() / "agentes" / f"{papel}.md"


def instrucoes_projeto(raiz: Path, papel: str) -> Path:
    return pasta_projeto(raiz) / "agentes" / f"{papel}.md"
