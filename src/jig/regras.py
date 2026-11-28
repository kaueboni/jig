"""Regras aprendidas: política aprovada por você, injetada no prompt dos papéis escolhidos.

Arquivos (markdown, editáveis à mão; editar e desativar é no arquivo):
- `~/.jig/projetos/<projeto>/regras.md`: regras do projeto;
- `~/.jig/regras.md`: regras globais (todos os projetos).

Um bloco por regra::

    ## R4 · developer, auditor
    Leia segredos de config.py; nos testes, use a fixture env_teste.
    > origem: resposta ao PRD-003 (T3), 28/11/2026

Para desativar sem apagar, acrescente "(desativada)" no título.

Propostas: depois de cada `jig responder` com orientação, uma sessão curta (modelo do advisor)
devolve `REGRA:` e `PAPEIS:`, ou `NENHUMA`. A proposta fica em
`~/.jig/projetos/<projeto>/regras-propostas.json` e vira item da Inbox; só vale depois de aprovada.

Métricas (aproximação, a partir dos eventos):
- "sessões que receberam": sessões cujo prompt levou a regra (`sessao_inicio.regras`);
- "paradas evitadas": sessões que citaram a regra (`[R4]` no texto final), terminaram ok, na primeira
  rodada da tarefa, e não foram reprovadas nem seguidas de estacionamento na mesma tarefa.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Awaitable, Callable

from jig import caminhos
from jig.registro import home_jig
from jig.runtime.base import PAPEIS, Pedido, Quota, Resposta

LIMITE_POR_PAPEL = 15  # acima disso o painel avisa: instruções longas derrubam a aderência dos modelos

_TITULO = re.compile(r"^##\s+(R\d+)\s*(?:·|-|—)\s*(.*?)\s*$")
_ORIGEM = re.compile(r"^>\s*origem\s*:\s*(.*)$", re.IGNORECASE)
_CITACAO = re.compile(r"\[(R\d+)\]")
_REGRA = re.compile(r"^\s*\**REGRA\**\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)
_PAPEIS = re.compile(r"^\s*\**PAP[EÉ]IS\**\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)


@dataclass
class Regra:
    id: str
    texto: str
    papeis: list[str]
    escopo: str  # "projeto" ou "global"
    origem: str = ""
    ativa: bool = True
    arquivo: str = ""

    def como_dict(self) -> dict:
        return asdict(self)


@dataclass
class Proposta:
    id: str
    texto: str
    papeis: list[str]
    origem: str
    prd: str = ""
    tarefa: str = ""
    resposta: str = ""
    escopo: str = "projeto"
    status: str = "proposta"  # proposta | aprovada | descartada
    criada: str = ""
    motivo: str = ""  # de onde veio: resposta, armadilha repetida
    extras: dict = field(default_factory=dict)

    def como_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------- arquivos


def arquivo_global() -> Path:
    return home_jig() / "regras.md"


def arquivo_projeto(raiz: Path) -> Path:
    return caminhos.pasta_projeto(raiz) / "regras.md"


def arquivo_propostas(raiz: Path) -> Path:
    return caminhos.pasta_projeto(raiz) / "regras-propostas.json"


def _papeis(texto: str) -> list[str]:
    achados = [p.strip().lower() for p in re.split(r"[,;/]| e ", texto) if p.strip()]
    achados = ["tech-lead" if p in ("techlead", "tech lead", "tech_lead") else p for p in achados]
    return [p for p in PAPEIS if p in achados] or list(PAPEIS)


def ler_arquivo(caminho: Path, escopo: str) -> list[Regra]:
    try:
        linhas = caminho.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return []
    regras: list[Regra] = []
    atual: Regra | None = None
    corpo: list[str] = []

    def fechar() -> None:
        if atual is not None:
            atual.texto = "\n".join(corpo).strip()
            if atual.texto:
                regras.append(atual)

    for linha in linhas:
        m = _TITULO.match(linha)
        if m:
            fechar()
            rid, resto = m.groups()
            ativa = "(desativada)" not in resto.lower()
            resto = re.sub(r"\(desativada\)", "", resto, flags=re.IGNORECASE)
            atual, corpo = Regra(rid, "", _papeis(resto), escopo, ativa=ativa, arquivo=str(caminho)), []
            continue
        if atual is None:
            continue
        o = _ORIGEM.match(linha.strip())
        if o:
            atual.origem = o.group(1).strip()
        elif linha.startswith("## "):
            fechar()
            atual = None
        else:
            corpo.append(linha)
    fechar()
    return regras


def todas(raiz: Path) -> list[Regra]:
    """Regras do projeto e globais (ativas e desativadas)."""
    return ler_arquivo(arquivo_projeto(raiz), "projeto") + ler_arquivo(arquivo_global(), "global")


def ativas_para(raiz: Path, papel: str) -> list[Regra]:
    return [r for r in todas(raiz) if r.ativa and papel in r.papeis]


def para_prompt(raiz: Path, papel: str) -> list[dict]:
    return [{"id": r.id, "texto": r.texto} for r in ativas_para(raiz, papel)]


def excesso(raiz: Path) -> dict[str, int]:
    """Papéis com mais regras ativas do que o limite: {papel: quantidade}."""
    contagem = {p: len(ativas_para(raiz, p)) for p in PAPEIS}
    return {p: n for p, n in contagem.items() if n > LIMITE_POR_PAPEL}


# ---------------------------------------------------------------- propostas


def _ler_json(caminho: Path) -> list[dict]:
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return dados if isinstance(dados, list) else []


def _gravar_json(caminho: Path, dados: list[dict]) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    tmp = caminho.with_name(caminho.name + ".tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, caminho)


def propostas(raiz: Path, so_abertas: bool = True) -> list[Proposta]:
    conhecidos = set(Proposta.__dataclass_fields__)
    lista = [Proposta(**{k: v for k, v in d.items() if k in conhecidos}) for d in _ler_json(arquivo_propostas(raiz))]
    return [p for p in lista if p.status == "proposta"] if so_abertas else lista


def proximo_id() -> str:
    """O próximo R<n>, único na máquina (regras globais, de todos os projetos e propostas)."""
    numeros = [int(r.id[1:]) for r in ler_arquivo(arquivo_global(), "global")]
    pasta = home_jig() / "projetos"
    if pasta.exists():
        for proj in pasta.iterdir():
            numeros += [int(r.id[1:]) for r in ler_arquivo(proj / "regras.md", "projeto")]
            numeros += [int(str(d.get("id", "R0"))[1:] or 0) for d in _ler_json(proj / "regras-propostas.json")
                        if str(d.get("id", "")).startswith("R") and str(d.get("id"))[1:].isdigit()]
    return f"R{max(numeros, default=0) + 1}"


def registrar_proposta(raiz: Path, texto: str, papeis: list[str], origem: str, **extras) -> Proposta:
    p = Proposta(proximo_id(), texto.strip(), [x for x in papeis if x in PAPEIS] or list(PAPEIS), origem,
                 criada=datetime.now().isoformat(timespec="seconds"), **extras)
    lista = _ler_json(arquivo_propostas(raiz))
    lista.append(p.como_dict())
    _gravar_json(arquivo_propostas(raiz), lista)
    return p


def interpretar(texto: str) -> tuple[str, list[str]] | None:
    """`REGRA:` e `PAPEIS:` da sessão de proposta; None para `NENHUMA` ou sem regra."""
    regras = _REGRA.findall(texto or "")
    if not regras or regras[-1].strip().upper().startswith("NENHUMA"):
        return None
    papeis = _PAPEIS.findall(texto or "")
    return regras[-1].strip(), _papeis(papeis[-1]) if papeis else list(PAPEIS)


def prompt_proposta(prd_id: str, alvo: str, pergunta: str, resposta: str, existentes: list[Regra]) -> str:
    ja = "\n".join(f"- [{r.id}] {r.texto}" for r in existentes if r.ativa) or "(nenhuma)"
    return f"""O dono do projeto respondeu a uma pendência do {prd_id} ({alvo}). Decida se a resposta contém uma regra GERAL, que deve valer para PRDs futuros deste projeto, e não algo específico deste PRD.

Pergunta: {pergunta}
Resposta: {resposta}

Regras que já existem (não repita):
{ja}

Responda só com duas linhas:
REGRA: a regra, em uma ou duas frases, no imperativo, sem citar este PRD
PAPEIS: os papéis a que ela se aplica, separados por vírgula, entre tech-lead, advisor, developer e auditor

Se não houver regra geral, responda só: REGRA: NENHUMA"""


RodarSessao = Callable[[Pedido, Quota], Awaitable[Resposta]]


async def propor(raiz: Path, projeto: str, prd_id: str, resposta: dict, cfg: dict, rodar_sessao: RodarSessao,
                 registro: Callable | None = None) -> Proposta | None:
    """Uma sessão curta, no modelo do advisor, sem ferramentas. Devolve a proposta registrada (ou None)."""
    from jig.config import modelo_do_papel

    texto = (resposta.get("texto") or "").strip()
    if not texto:
        return None
    m = modelo_do_papel(cfg, "advisor")
    pedido = Pedido(
        "advisor", prompt_proposta(prd_id, resposta.get("alvo", ""), resposta.get("pergunta", ""), texto, todas(raiz)),
        raiz, prd_id, pode_escrever=False, ferramentas=[], provider=m.provider, modelo=m.model or None,
        projeto=projeto, max_turnos=1,
    )
    r = await rodar_sessao(pedido, Quota())
    if r.erro:
        if registro:
            registro(f"não consegui propor uma regra: {r.erro}", prd=prd_id, papel="advisor", projeto=projeto)
        return None
    achado = interpretar(r.texto)
    if achado is None:
        return None
    regra, papeis = achado
    hoje = datetime.now().strftime("%d/%m/%Y")
    p = registrar_proposta(raiz, regra, papeis, f"resposta ao {prd_id} ({resposta.get('alvo', '')}), {hoje}",
                           prd=prd_id, tarefa=resposta.get("alvo", ""), resposta=texto, motivo="resposta")
    if registro:
        registro(f"regra proposta {p.id}: {p.texto}", prd=prd_id, papel="advisor", projeto=projeto, tipo="regra_proposta",
                 regra=p.id, papeis=p.papeis)
    return p


def _mudar_status(raiz: Path, rid: str, status: str, **campos) -> Proposta:
    lista = _ler_json(arquivo_propostas(raiz))
    for d in lista:
        if d.get("id") == rid and d.get("status") == "proposta":
            d.update(status=status, **campos)
            _gravar_json(arquivo_propostas(raiz), lista)
            conhecidos = set(Proposta.__dataclass_fields__)
            return Proposta(**{k: v for k, v in d.items() if k in conhecidos})
    raise KeyError(f"não há proposta aberta {rid}")


def aprovar(raiz: Path, rid: str, texto: str | None = None, escopo: str | None = None, papeis: list[str] | None = None) -> Regra:
    """Grava a regra no arquivo do projeto (ou global) e fecha a proposta. O painel pode editar antes."""
    atual = next((p for p in propostas(raiz) if p.id == rid), None)
    if atual is None:
        raise KeyError(f"não há proposta aberta {rid}")
    texto = (texto or atual.texto).strip()
    escopo = escopo or atual.escopo or "projeto"
    papeis = [p for p in (papeis or atual.papeis) if p in PAPEIS] or list(PAPEIS)
    caminho = arquivo_global() if escopo == "global" else arquivo_projeto(raiz)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    existente = caminho.read_text(encoding="utf-8") if caminho.exists() else (
        "# Regras aprendidas" + (" (globais)" if escopo == "global" else "") + "\n\n"
        "Uma regra por bloco. Edite à vontade; para desativar, acrescente (desativada) no título.\n"
    )
    bloco = f"\n## {rid} · {', '.join(papeis)}\n{texto}\n> origem: {atual.origem}\n"
    caminho.write_text(existente.rstrip("\n") + "\n" + bloco, encoding="utf-8")
    _mudar_status(raiz, rid, "aprovada", texto=texto, escopo=escopo, papeis=papeis)
    return Regra(rid, texto, papeis, escopo, atual.origem, True, str(caminho))


def descartar(raiz: Path, rid: str) -> Proposta:
    return _mudar_status(raiz, rid, "descartada")


# ---------------------------------------------------------------- métricas


def citadas(texto: str) -> list[str]:
    return sorted(set(_CITACAO.findall(texto or "")), key=lambda x: int(x[1:]))


def metricas(eventos: list[dict]) -> dict[str, dict]:
    """{id: {"sessoes": n, "evitadas": n}} a partir dos eventos (veja a nota no topo do módulo)."""
    falhas = {e.get("sessao") for e in eventos
              if (e.get("tipo") == "veredito" and e.get("resultado") in ("reprovado", "bloqueio"))
              or (e.get("tipo") == "verificacao" and e.get("ok") is False)}
    estacionou = {(e.get("projeto"), e.get("prd"), ((e.get("pendencia") or {}).get("onde_parou") or {}).get("tarefa"))
                  for e in eventos if e.get("tipo") == "estacionado"}
    inicio = {e.get("sessao"): e for e in eventos if e.get("tipo") == "sessao_inicio"}
    saida: dict[str, dict] = {}
    for e in inicio.values():
        for rid in e.get("regras") or []:
            saida.setdefault(rid, {"sessoes": 0, "evitadas": 0})["sessoes"] += 1
    for e in eventos:
        if e.get("tipo") != "sessao_fim" or e.get("resultado") != "ok":
            continue
        ini = inicio.get(e.get("sessao")) or {}
        if (ini.get("rodada") or 1) > 1 or e.get("sessao") in falhas:
            continue
        if (e.get("projeto"), e.get("prd"), ini.get("tarefa")) in estacionou:
            continue
        for rid in e.get("regras_citadas") or []:
            saida.setdefault(rid, {"sessoes": 0, "evitadas": 0})["evitadas"] += 1
    return saida
