"""A pessoa no circuito: pendências tipadas quando um PRD estaciona e a resposta que o faz andar.

Uma pendência é gravada em `estado.pendencia` (e no evento `estacionado`) com:
`tipo` (tarefa-bloqueada | spec-reprovada | erro | sem-github), `rotulo`, `pergunta` (uma frase),
`contexto`, `parecer`, `acoes` (as opções, com uma `sugestao`) e `onde_parou`.

Responder (`jig responder` ou o painel) grava `estado.resposta`, que o executor consome no próximo
turno, devolve o PRD para a fila e o põe no topo. O `INBOX.md` continua como registro legível.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from jig import prd as prdmod
from jig.estado import EstadoPrd

TIPOS = ("tarefa-bloqueada", "spec-reprovada", "erro", "sem-github")
ROTULOS = {
    "tarefa-bloqueada": "Tarefa bloqueada",
    "spec-reprovada": "Spec reprovada 2×",
    "erro": "Erro do ambiente",
    "sem-github": "Pronto, sem GitHub",
}

_PERGUNTA = re.compile(r"^\s*\**PERGUNTA\**\s*:\s*\**\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)
_SUGESTAO = re.compile(r"^\s*\**SUGEST[AÃ]O\**\s*:\s*\**\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)


class RespostaInvalida(ValueError):
    pass


# ---------------------------------------------------------------- montar a pendência


def primeira_frase(texto: str, limite: int = 200) -> str:
    """A primeira frase útil de um parecer (sem VEREDITO/BLOQUEIO: e sem markdown)."""
    for linha in (texto or "").splitlines():
        limpa = re.sub(r"^[#>*\-\s]+|\*\*", "", linha).strip()
        limpa = re.sub(r"^(BLOQUEIO|VEREDITO)\s*:\s*", "", limpa, flags=re.IGNORECASE).strip()
        if not limpa or limpa.upper() in ("APROVADO", "REPROVADO"):
            continue
        m = re.match(r"(.+?[.?!])(\s|$)", limpa)
        return (m.group(1) if m else limpa)[:limite]
    return ""


def extrair_pergunta(parecer: str) -> tuple[str, str]:
    """(pergunta, sugestão) das linhas finais `PERGUNTA:` e `SUGESTAO:`; sem elas, a primeira frase."""
    perguntas, sugestoes = _PERGUNTA.findall(parecer or ""), _SUGESTAO.findall(parecer or "")
    pergunta = perguntas[-1] if perguntas else primeira_frase(parecer)
    return pergunta, (sugestoes[-1] if sugestoes else "")


def _acao(id_: str, rotulo: str, descricao: str, texto: bool = False, sugerido: str = "", comando: str = "") -> dict:
    a = {"id": id_, "rotulo": rotulo, "descricao": descricao, "texto": texto}
    if sugerido:
        a["sugerido"] = sugerido
    if comando:
        a["comando"] = comando
    return a


def spec_reprovada(parecer: str) -> dict:
    pergunta, sugestao = extrair_pergunta(parecer)
    return {
        "tipo": "spec-reprovada",
        "rotulo": ROTULOS["spec-reprovada"],
        "pergunta": pergunta or "O que falta no PRD para a spec ser aprovada?",
        "contexto": "O advisor reprovou a spec duas vezes, mesmo depois da correção do tech-lead. "
                    "Sem a sua decisão, o auditor não tem como conferir as tarefas.",
        "parecer": parecer.strip()[:4000],
        "acoes": [
            _acao("orientar", "Responder e refazer a spec",
                  "Sua resposta entra no PRD e vai para o tech-lead. O advisor revisa de novo.", texto=True, sugerido=sugestao),
            _acao("aprovar", "Aprovar a spec como está", "Ignora o parecer e segue para as tarefas."),
        ],
        "sugestao": "orientar",
        "onde_parou": {"fase": "spec", "tarefa": "spec"},
    }


def tarefa_bloqueada(tid: str, titulo: str, parecer: str, rodadas: int, bloqueio: bool) -> dict:
    pergunta, sugestao = extrair_pergunta(parecer)
    if bloqueio:
        contexto = f"A {tid} ({titulo}) falhou nas {rodadas} rodadas e o advisor bloqueou: falta algo que só você pode decidir."
    else:
        contexto = f"A {tid} ({titulo}) foi reprovada em todas as rodadas, inclusive depois do diagnóstico do advisor."
    return {
        "tipo": "tarefa-bloqueada",
        "rotulo": ROTULOS["tarefa-bloqueada"],
        "pergunta": pergunta or f"Como o developer deve resolver a {tid}?",
        "contexto": contexto,
        "parecer": parecer.strip()[:4000],
        "acoes": [
            _acao("orientar", "Orientar o developer",
                  "Vai para o developer e para o auditor; as rodadas recomeçam do zero.", texto=True, sugerido=sugestao),
            _acao("pular", f"Pular a {tid}", "Segue para a próxima tarefa e anota no PR que esta ficou de fora."),
        ],
        "sugestao": "orientar",
        "onde_parou": {"fase": "tarefas", "tarefa": tid, "rodada": rodadas + 1},
    }


def erro(motivo: str, onde: dict | None = None) -> dict:
    return {
        "tipo": "erro",
        "rotulo": ROTULOS["erro"],
        "pergunta": "O ambiente falhou. Corrija a causa e retome.",
        "contexto": primeira_frase(motivo, 300) or motivo[:300],
        "parecer": motivo.strip()[:4000],
        "acoes": [
            _acao("retomar", "Retomar", "Volta para a fila e continua exatamente de onde parou."),
            _acao("doctor", "Conferir com jig doctor", "Mostra o que falta nesta máquina (não muda o PRD).", comando="jig doctor"),
        ],
        "sugestao": "retomar",
        "onde_parou": onde or {},
    }


def sem_github(branch: str) -> dict:
    return {
        "tipo": "sem-github",
        "rotulo": ROTULOS["sem-github"],
        "pergunta": f"Todas as tarefas estão prontas na branch {branch}. Abrir o PR?",
        "contexto": "O projeto não tem GitHub configurado em .jig/config.toml, então o Jig não abriu o PR.",
        "parecer": "",
        "acoes": [
            _acao("retomar", "Abrir o PR agora", "Configure `github` em .jig/config.toml; o Jig faz o push e abre o PR em rascunho."),
        ],
        "sugestao": "retomar",
        "onde_parou": {"fase": "fim"},
    }


# ---------------------------------------------------------------- responder


@dataclass
class Local:
    projeto: str
    raiz: Path
    caminho: Path  # o arquivo do PRD no backlog
    prd_id: str


def localizar(prd_id: str, projeto: str | None = None, cwd: Path | None = None) -> Local:
    """Acha o PRD nos projetos registrados. Ids se repetem entre repositórios: aceita `projeto/PRD-xxx`."""
    from jig import projeto as projmod, registro

    if "/" in prd_id and not projeto:
        projeto, prd_id = prd_id.rsplit("/", 1)
    candidatos = registro.listar()
    if projeto:
        candidatos = [p for p in candidatos if p["nome"] == projeto]
    elif cwd is not None:
        raiz_atual = projmod.raiz_git(cwd)
        if raiz_atual is not None:
            atuais = [p for p in candidatos if Path(p["caminho"]).resolve() == Path(raiz_atual).resolve()]
            candidatos = atuais or candidatos
    achados = []
    for p in candidatos:
        raiz = Path(p["caminho"])
        caminho = prdmod.encontrar(raiz / ".jig" / "backlog", prd_id)
        if caminho is not None:
            achados.append(Local(p["nome"], raiz, caminho, prdmod.ler(caminho).id))
    if not achados:
        raise RespostaInvalida(f"{prd_id} não está no backlog de nenhum projeto registrado" + (f" ({projeto})" if projeto else ""))
    if len(achados) > 1:
        nomes = ", ".join(a.projeto for a in achados)
        raise RespostaInvalida(f"{prd_id} existe em mais de um projeto ({nomes}); use projeto/{prd_id} ou --projeto")
    return achados[0]


def ordem_do_topo(backlog: Path) -> int:
    """Um valor de `ordem` menor que todos os da fila."""
    ordens = [int(p.meta["ordem"]) for p in prdmod.listar(backlog) if str(p.meta.get("ordem", "")).lstrip("-").isdigit()]
    return min(ordens + [1]) - 1


def responder(local: Local, acao: str | None, texto: str = "", registro: Callable | None = None) -> dict:
    """Grava a resposta, devolve o PRD para a fila (no topo) e registra o evento `resposta`.
    Devolve a resposta gravada."""
    p = prdmod.ler(local.caminho)
    estado = EstadoPrd.carregar(local.raiz, p.id)
    pend = estado.pendencia
    if p.status != "estacionado" or not pend:
        raise RespostaInvalida(f"{p.id} não está esperando resposta (status: {p.status})")
    texto = (texto or "").strip()
    acoes = {a["id"]: a for a in pend.get("acoes", [])}
    if not acao:
        acao = "orientar" if texto and "orientar" in acoes else pend.get("sugestao") or next(iter(acoes), "")
    if acao not in acoes:
        raise RespostaInvalida(f"ação {acao!r} não vale aqui; opções: {', '.join(acoes)}")
    if acoes[acao].get("comando") and not acoes[acao].get("texto"):
        raise RespostaInvalida(f"{acao} não responde a pendência; rode `{acoes[acao]['comando']}` no terminal")
    if acoes[acao].get("texto") and not texto:
        texto = acoes[acao].get("sugerido", "")
        if not texto:
            raise RespostaInvalida(f"a ação {acao} precisa de um texto (a sua orientação)")
    alvo = (pend.get("onde_parou") or {}).get("tarefa") or "spec"
    agora = datetime.now().isoformat(timespec="seconds")
    resposta = {"acao": acao, "texto": texto, "alvo": alvo, "tipo": pend.get("tipo"), "pergunta": pend.get("pergunta", ""),
                "rotulo": acoes[acao]["rotulo"], "em": agora}
    estado.resposta = resposta
    estado.respostas.append(resposta)
    estado.decisoes.append(f"você ({alvo}): {acoes[acao]['rotulo']}" + (f" — {texto}" if texto else ""))
    estado.pendencia = None
    estado.salvar(local.raiz, p.id)
    from jig import memoria

    if texto:
        memoria.anotar_decisao(local.raiz, p.id, alvo, pend.get("pergunta", ""), texto)
    elif acao in ("aprovar", "pular"):
        memoria.anotar_decisao(local.raiz, p.id, alvo, pend.get("pergunta", ""), acoes[acao]["rotulo"])

    prdmod.mudar_campo(local.caminho, "ordem", ordem_do_topo(local.raiz / ".jig" / "backlog"))
    prdmod.mudar_status(local.caminho, "pronto")
    with (local.raiz / ".jig" / "INBOX.md").open("a", encoding="utf-8") as f:
        f.write(f"\n### Respondido {datetime.now():%d/%m %H:%M}: {acoes[acao]['rotulo']}" + (f"\n\n{texto}\n" if texto else "\n"))
    if registro:
        registro(f"você respondeu: {acoes[acao]['rotulo']}" + (f" — {texto[:120]}" if texto else ""),
                 prd=p.id, papel="você", projeto=local.projeto, tipo="resposta", acao=acao, alvo=alvo, texto_resposta=texto)
    return resposta
