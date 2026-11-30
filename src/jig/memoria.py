"""Memória compartilhada entre harnesses, sem nenhuma chamada extra de modelo.

Tudo vem dos eventos, do git e do bloco `RESUMO:` que o próprio agente escreve. Arquivos em
`~/.jig/projetos/<projeto>/memoria/` (markdown e JSON comuns, editáveis à mão):

- `checkpoints/<PRD>.jsonl`: uma linha por evento relevante (arquivo lido/editado, comando,
  verificação, veredito), gravada durante a sessão: uma sessão que cai de repente ainda deixa o
  estado recente;
- `handoffs/<id>.json`: os handoffs tipados (handoff.py);
- `paginas/arquitetura.md`, `decisoes.md`, `comandos.md`, `armadilhas.md`: a memória do projeto.
  Cada linha leva a origem; o Jig acrescenta e deduplica, você edita à vontade.

No início de toda sessão entra um resumo com teto (~1.500 tokens): o handoff aberto, se houver;
Decisões e Comandos sempre; e as linhas de Arquitetura e Armadilhas cujos caminhos casam com os
arquivos da tarefa. O que não cabe sai do mais antigo para o mais novo.

Memória não é regra: é contexto não revisado. Quando a mesma armadilha aparece em dois ou mais PRDs,
o Jig propõe uma regra na Inbox.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from jig import caminhos

TETO_TOKENS = 1500
CABECA_PAGINAS = "Memória do projeto (contexto não revisado; na dúvida, confira no código):\n\n"
PAGINAS = {
    "arquitetura": "Arquitetura",
    "decisoes": "Decisões",
    "comandos": "Comandos",
    "armadilhas": "Armadilhas",
}
GATILHOS = {
    "arquitetura": "quando a tarefa toca os arquivos citados",
    "decisoes": "todas as sessões",
    "comandos": "todas as sessões",
    "armadilhas": "quando a tarefa toca os arquivos citados",
}
ORIGENS = {
    "arquitetura": "linhas APRENDI: do tech-lead",
    "decisoes": "suas respostas",
    "comandos": ".jig/config.toml e verificações que passaram",
    "armadilhas": "rodadas que falharam e depois passaram",
}
CABECALHOS = {
    "arquitetura": "Fatos duráveis do projeto, das linhas APRENDI: do tech-lead.",
    "decisoes": "Suas respostas às pendências. Valem para as próximas sessões.",
    "comandos": "Comandos de verificação do projeto e os que passaram.",
    "armadilhas": "arquivo: erro → o que resolveu (PRD Tx), de rodadas que falharam e depois passaram.",
}

_RESUMO = re.compile(r"^[ \t>#*_-]*RESUMO\b[^\n:]{0,30}:?[ \t*_]*", re.IGNORECASE | re.MULTILINE)
_CAMPO = re.compile(r"^[ \t>#*_-]*(FEITO|TENTADO|PR[OÓ]XIMO(?: PASSO)?|APRENDI(?:ZADOS?)?)[ \t*_]*:[ \t*_]*(.*)$", re.IGNORECASE)
_CAMINHO = re.compile(r"`([^`\s]+)`|(?<![\w/.-])((?:[\w.-]+/)+[\w.-]+|[\w-]+\.[a-zA-Z]{1,5})(?![\w/])")


def estimar_tokens(texto: str) -> int:
    """Estimativa por caracteres (~4 por token), boa o bastante para o teto."""
    return (len(texto or "") + 3) // 4


def pasta(raiz: Path) -> Path:
    return caminhos.pasta_projeto(raiz) / "memoria"


def arquivo_pagina(raiz: Path, nome: str) -> Path:
    return pasta(raiz) / "paginas" / f"{nome}.md"


# ---------------------------------------------------------------- bloco RESUMO


def extrair_resumo(texto: str) -> dict | None:
    """{feito, tentado, proximo, aprendi} do último bloco `RESUMO:`; None se não houver."""
    blocos = list(_RESUMO.finditer(texto or ""))
    if not blocos:
        return None
    campos: dict[str, list[str]] = {}
    atual = None
    for linha in texto[blocos[-1].end():].splitlines():
        m = _CAMPO.match(linha)
        if not m and linha.lstrip().upper().startswith(("VEREDITO", "#", "MOTIVO")):
            break
        if m:
            atual = {"F": "FEITO", "T": "TENTADO", "P": "PROXIMO", "A": "APRENDI"}[m.group(1).upper()[0]]
            campos.setdefault(atual, []).append(m.group(2).strip())
        elif not linha.strip():
            atual = None
        elif atual:
            campos[atual].append(linha.strip().lstrip("-* ").strip())
    resumo = {k.lower(): " ".join(x for x in v if x).strip() for k, v in campos.items()}
    if not any(resumo.values()):
        return None
    return {"feito": resumo.get("feito", ""), "tentado": resumo.get("tentado", ""),
            "proximo": resumo.get("proximo", ""), "aprendi": resumo.get("aprendi", "")}


# ---------------------------------------------------------------- checkpoints


def checkpoint(raiz: Path, prd_id: str, dados: dict) -> None:
    c = pasta(raiz) / "checkpoints" / f"{prd_id}.jsonl"
    c.parent.mkdir(parents=True, exist_ok=True)
    linha = {"em": datetime.now().isoformat(timespec="seconds"), **{k: v for k, v in dados.items() if v not in (None, "")}}
    with c.open("a", encoding="utf-8") as f:
        f.write(json.dumps(linha, ensure_ascii=False) + "\n")


def checkpoints(raiz: Path, prd_id: str, ultimos: int | None = None) -> list[dict]:
    c = pasta(raiz) / "checkpoints" / f"{prd_id}.jsonl"
    try:
        linhas = c.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    saida = []
    for linha in linhas[-ultimos:] if ultimos else linhas:
        try:
            saida.append(json.loads(linha))
        except json.JSONDecodeError:
            continue
    return saida


_EDICAO = re.compile(r"^(write|edit|multiedit|notebookedit|patch)$", re.IGNORECASE)
_LEITURA = re.compile(r"^(read|grep|glob|list|view)$", re.IGNORECASE)


def arquivos_tocados(raiz: Path, prd_id: str, ultimos: int = 40, so_editados: bool = False) -> list[str]:
    """Arquivos lidos/editados nos checkpoints mais recentes do PRD, do mais novo para o mais antigo."""
    vistos: list[str] = []
    for c in reversed(checkpoints(raiz, prd_id, ultimos * 3)):
        if c.get("tipo") != "ferramenta" or not c.get("alvo"):
            continue
        nome = str(c.get("ferramenta", ""))
        if _EDICAO.match(nome) or (not so_editados and _LEITURA.match(nome)):
            alvo = str(c["alvo"])
            if "/" in alvo or "." in alvo:
                if alvo not in vistos:
                    vistos.append(alvo)
        if len(vistos) >= ultimos:
            break
    return vistos


# ---------------------------------------------------------------- páginas


def _cabecalho(nome: str) -> str:
    return f"# {PAGINAS[nome]}\n\n{CABECALHOS[nome]} Edite à vontade.\n"


def linhas_pagina(raiz: Path, nome: str) -> list[str]:
    try:
        texto = arquivo_pagina(raiz, nome).read_text(encoding="utf-8-sig")
    except OSError:
        return []
    return [l for l in texto.splitlines() if l.lstrip().startswith(("- ", "* "))]


def _normalizar(linha: str) -> str:
    sem_origem = re.sub(r"\s*\((?:[^()]*\b(?:PRD-\d+|sua resposta|config\.toml|verificação)[^()]*)\)\s*$", "", linha)
    return re.sub(r"\s+", " ", sem_origem.lstrip("-* ").strip().lower())


def acrescentar(raiz: Path, nome: str, texto: str, origem: str) -> bool:
    """Acrescenta `- texto (origem)` à página, se não houver uma linha igual. Devolve se acrescentou."""
    texto = " ".join((texto or "").split())
    if not texto:
        return False
    linha = f"- {texto}" + (f" ({origem})" if origem else "")
    chave = _normalizar(linha)
    if any(_normalizar(l) == chave for l in linhas_pagina(raiz, nome)):
        return False
    c = arquivo_pagina(raiz, nome)
    c.parent.mkdir(parents=True, exist_ok=True)
    atual = c.read_text(encoding="utf-8") if c.exists() else _cabecalho(nome)
    c.write_text(atual.rstrip("\n") + "\n" + linha + "\n", encoding="utf-8")
    return True


def anotar_decisao(raiz: Path, prd_id: str, alvo: str, pergunta: str, resposta: str) -> bool:
    texto = f"{pergunta} → {resposta}" if pergunta else resposta
    return acrescentar(raiz, "decisoes", texto, f"sua resposta, {prd_id} {alvo}, {datetime.now():%d/%m/%Y}")


def anotar_comandos_do_config(raiz: Path, partes: list[dict]) -> None:
    for parte in partes or []:
        for tipo in ("testes", "lint"):
            cmd = (parte.get(tipo) or "").strip()
            if cmd:
                pasta_parte = parte.get("pasta") or "."
                acrescentar(raiz, "comandos", f"{tipo} ({pasta_parte}): `{cmd}`", ".jig/config.toml")


def anotar_comando_que_passou(raiz: Path, tipo: str, pasta_parte: str, comando: str, prd_id: str) -> bool:
    return acrescentar(raiz, "comandos", f"{tipo} ({pasta_parte or '.'}): `{comando}`", f"verificação ok no {prd_id}")


def anotar_armadilha(raiz: Path, arquivos: list[str], erro: str, resolveu: str, prd_id: str, tid: str) -> bool:
    alvo = ", ".join(f"`{a}`" for a in arquivos[:3]) or "(sem arquivo)"
    texto = f"{alvo}: {erro.strip()} → {resolveu.strip() or 'resolvido na rodada seguinte'}"
    return acrescentar(raiz, "armadilhas", texto, f"{prd_id} {tid}")


def anotar_aprendizado(raiz: Path, texto: str, prd_id: str) -> bool:
    return acrescentar(raiz, "arquitetura", texto, f"APRENDI do tech-lead, {prd_id}")


def caminhos_da_linha(linha: str) -> list[str]:
    return [a or b for a, b in _CAMINHO.findall(linha) if (a or b)]


def _casa(caminho: str, arquivos: list[str]) -> bool:
    c = caminho.strip("./").lower()
    for a in arquivos:
        x = a.strip("./").lower()
        if not x or not c:
            continue
        if c == x or x.endswith("/" + c) or c.endswith("/" + x) or (("/" not in c) and x.rsplit("/", 1)[-1] == c):
            return True
    return False


def armadilhas_repetidas(raiz: Path) -> dict[str, list[str]]:
    """{arquivo: [PRDs]} para arquivos com armadilhas em dois ou mais PRDs."""
    por_arquivo: dict[str, set[str]] = {}
    for linha in linhas_pagina(raiz, "armadilhas"):
        prds = set(re.findall(r"PRD-\d+", linha))
        cabeca = linha.split(":", 1)[0]
        for c in caminhos_da_linha(cabeca):
            por_arquivo.setdefault(c, set()).update(prds)
    return {c: sorted(p) for c, p in por_arquivo.items() if len(p) >= 2}


# ---------------------------------------------------------------- resumo no início da sessão


@dataclass
class Resumo:
    texto: str = ""
    tokens: int = 0
    paginas: list[str] = field(default_factory=list)  # nomes das páginas que entraram
    handoff: str | None = None  # id do handoff entregue
    handoff_tokens: int = 0

    def descricao(self) -> list[str]:
        """As linhas que o log da sessão registra."""
        def n(x: int) -> str:
            return f"{x:,}".replace(",", ".")

        linhas = []
        if self.handoff:
            linhas.append(f"recebeu o handoff {self.handoff} ({n(self.handoff_tokens)} tokens)")
        if self.paginas:
            pags = ", ".join(PAGINAS[p] for p in self.paginas)
            linhas.append(f"memória do projeto: {pags} ({n(self.tokens - self.handoff_tokens)} tokens)")
        return linhas


def arquivos_da_tarefa(plano: str, tid: str | None) -> list[str]:
    """Caminhos citados no título e nas linhas da tarefa no plano."""
    if not plano or not tid:
        return []
    linhas = plano.splitlines()
    saida: list[str] = []
    for i, linha in enumerate(linhas):
        if re.match(rf"^\s*-\s*\[[ xX]\]\s*{re.escape(tid)}\b", linha):
            bloco = [linha]
            for seguinte in linhas[i + 1:]:
                if re.match(r"^\s*-\s*\[[ xX]\]\s*T\d+", seguinte):
                    break
                bloco.append(seguinte)
            for l in bloco:
                saida += caminhos_da_linha(l)
            break
    return saida


def resumo(raiz: Path, papel: str = "", prd_id: str | None = None, tarefa: str | None = None,
           arquivos: list[str] | None = None, handoff: dict | None = None, teto: int = TETO_TOKENS) -> Resumo:
    """O resumo do início da sessão, dentro do teto. `handoff` (aberto) entra primeiro."""
    from jig import handoff as handoffmod

    r = Resumo()
    blocos: list[str] = []
    restante = teto
    if handoff:
        texto_h = handoffmod.texto(handoff)
        r.handoff, r.handoff_tokens = handoff["id"], estimar_tokens(texto_h)
        blocos.append(texto_h)
        restante -= r.handoff_tokens

    arquivos = list(arquivos or [])
    if prd_id:
        arquivos += arquivos_tocados(raiz, prd_id, 20)
    candidatos: list[tuple[str, list[str]]] = []
    for nome in ("decisoes", "comandos"):
        candidatos.append((nome, linhas_pagina(raiz, nome)))
    for nome in ("arquitetura", "armadilhas"):
        linhas = [l for l in linhas_pagina(raiz, nome) if any(_casa(c, arquivos) for c in caminhos_da_linha(l))]
        candidatos.append((nome, linhas))
    # corta do mais antigo: as linhas de cada página estão em ordem de chegada
    escolhidas = {nome: list(linhas) for nome, linhas in candidatos}

    def montar() -> str:
        partes = []
        for nome, linhas in escolhidas.items():
            if linhas:
                partes.append(f"### {PAGINAS[nome]}\n" + "\n".join(linhas))
        return (CABECA_PAGINAS + "\n\n".join(partes)) if partes else ""

    texto_p = montar()
    while texto_p and estimar_tokens(texto_p) > max(restante, 0):
        # remove a linha mais antiga da página mais longa
        maior = max(escolhidas, key=lambda n: sum(len(l) for l in escolhidas[n]))
        escolhidas[maior].pop(0)
        texto_p = montar()
    if texto_p:
        r.paginas = [n for n, l in escolhidas.items() if l]
        blocos.append(texto_p)
    r.texto = "\n\n".join(blocos)
    r.tokens = r.handoff_tokens + (estimar_tokens(blocos[-1]) if texto_p else 0)
    return r


def paginas_info(raiz: Path) -> list[dict]:
    """Para o painel: texto, origem, quando entra e caminho de cada página."""
    saida = []
    for nome, titulo in PAGINAS.items():
        c = arquivo_pagina(raiz, nome)
        try:
            texto = c.read_text(encoding="utf-8")
            mtime = datetime.fromtimestamp(c.stat().st_mtime).isoformat(timespec="seconds")
        except OSError:
            texto, mtime = "", None
        saida.append({"id": nome, "titulo": titulo, "texto": texto, "linhas": len(linhas_pagina(raiz, nome)),
                      "origem": ORIGENS[nome], "gatilho": GATILHOS[nome], "caminho": str(c), "atualizada": mtime})
    return saida
