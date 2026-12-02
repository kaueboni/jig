"""O turno do Jig: pega PRDs prontos e leva cada um até um PR em rascunho.

As regras do processo (ordem, rodadas, paradas, quota, fallback, commits, push) são código aqui.
Os modelos só fazem o que precisa de inteligência: spec, código, auditoria e conselho.
"""

from __future__ import annotations

import json
import re
import traceback
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Awaitable, Callable

from jig import skills as skillsmod
from jig import camadas, config, gitops, handoff as handoffmod, hitl, memoria, notificacao, prd as prdmod, regras as regrasmod, troca
from jig.config import modelo_do_papel, SECOES_PAPEL
from jig.estado import EstadoCorrompido, EstadoPrd
from jig.registro import home_jig
from jig.runtime import erros
from jig.runtime.base import CLAUDE_CODE, Pedido, Quota, Resposta, harness_de, resumir_erro
from jig.trava import (  # noqa: F401  (reexportados para a CLI e os testes)
    arquivo_parar,
    arquivo_trava,
    criar_trava,
    pedir_parada,
    renovar_trava,
    soltar_trava,
    trava_ativa,
)

RodarSessao = Callable[[Pedido, Quota], Awaitable[Resposta]]

LEITURA = ["Read", "Grep", "Glob", "Skill"]
ESCRITA = ["Write", "Edit"]
TAREFA = re.compile(r"^\s*-\s*\[( |x|X)\]\s*(T\d+)\s*[:.)\-–—]\s*(.+?)\s*$", re.MULTILINE)
VEREDITO = re.compile(r"\bVEREDITO\**\s*:\s*\**\s*(APROVADO|REPROVADO)\b", re.IGNORECASE)


# ---------------------------------------------------------------- quota em disco


def salvar_quota(q: Quota) -> None:
    caminho = home_jig() / "quota.json"
    caminho.parent.mkdir(parents=True, exist_ok=True)
    dados = {**q.__dict__, "em": datetime.now().isoformat(timespec="seconds")}
    caminho.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")


def ler_quota() -> dict:
    try:
        return json.loads((home_jig() / "quota.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def tarefas(plano: str) -> list[tuple[str, str, bool]]:
    return [(m.group(2).upper(), m.group(3), m.group(1).lower() == "x") for m in TAREFA.finditer(plano)]


MOTIVO = re.compile(r"^[\s>*_-]*(?:MOTIVO|BLOQUEIO)\**\s*:\s*\**\s*(.+)$", re.IGNORECASE | re.MULTILINE)
MOTIVO_MAX = 300


def motivo(texto: str) -> str:
    """Por que o auditor ou o advisor decidiu assim, em uma frase: a linha MOTIVO: (ou BLOQUEIO:);
    sem ela, o último parágrafo antes do VEREDITO, sem marcação de lista."""
    texto = texto or ""
    achados = MOTIVO.findall(texto)
    if achados:
        frase = achados[-1]
    else:
        antes = VEREDITO.split(texto)[0] if VEREDITO.search(texto) else texto
        paragrafos = [p for p in re.split(r"\n\s*\n", antes) if p.strip() and not p.strip().upper().startswith(("RESUMO", "FEITO", "PROXIMO"))]
        frase = paragrafos[-1] if paragrafos else ""
    frase = " ".join(re.sub(r"^[\s>*#_-]+|\*\*", "", linha).strip() for linha in frase.splitlines()).strip()
    return frase if len(frase) <= MOTIVO_MAX else frase[:MOTIVO_MAX].rstrip() + "…"


def veredito(texto: str) -> bool:
    achados = VEREDITO.findall(texto or "")
    return bool(achados) and achados[-1].upper() == "APROVADO"


def dentro_da_janela(janela: str, agora: datetime | None = None) -> bool:
    if not janela:
        return True
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*$", janela)
    if not m:
        return True
    h1, m1, h2, m2 = map(int, m.groups())
    agora = agora or datetime.now()
    atual, ini, fim = agora.hour * 60 + agora.minute, h1 * 60 + m1, h2 * 60 + m2
    return ini <= atual < fim if ini <= fim else atual >= ini or atual < fim


# ---------------------------------------------------------------- prompts


def _prompt_techlead(prd_texto: str, docs: str, partes: list[dict]) -> str:
    return f"""Leia o PRD abaixo e o código do repositório, e escreva dois arquivos:

1. `{docs}/spec.md`: a spec técnica. Como a feature vai ser feita neste código: arquivos que mudam, contratos (entradas e saídas de funções, APIs, eventos), riscos e o que os testes precisam cobrir. Curta e concreta.
2. `{docs}/plano.md`: as tarefas, na ordem, no formato do processo.

Comandos de verificação do projeto: {json.dumps(partes, ensure_ascii=False)}.

PRD:
{prd_texto}"""


def _prompt_correcao_spec(docs: str, parecer: str) -> str:
    return f"""O advisor reprovou a spec. Corrija `{docs}/spec.md` e `{docs}/plano.md` (mantendo o formato `- [ ] T1: título` no plano) para resolver exatamente estes pontos:

{parecer}"""


def _prompt_resposta_spec(docs: str, resposta: dict) -> str:
    return f"""O dono do projeto respondeu à dúvida que travou a spec. A resposta dele vale como parte do PRD e tem prioridade sobre o parecer anterior do advisor.

Pergunta: {resposta.get("pergunta", "")}
Resposta: {resposta["texto"]}

Atualize `{docs}/spec.md` e `{docs}/plano.md` (mantendo o formato `- [ ] T1: título` no plano) para seguir essa resposta."""


def _prompt_revisao_spec(prd_texto: str, docs: str) -> str:
    return f"""Revise `{docs}/spec.md` e `{docs}/plano.md` contra o PRD abaixo e o código.

Aprove se a spec é viável neste código, cobre todos os critérios de aceite e respeita o "Fora de escopo" e os "Limites do advisor". Se reprovar, liste só os problemas que impedem a implementação, cada um com a correção.

PRD:
{prd_texto}"""


def _prompt_developer(tarefa: tuple[str, str, bool], docs: str, partes: list[dict], retorno: str | None) -> str:
    tid, titulo, _ = tarefa
    base = f"""Implemente a tarefa {tid} ("{titulo}") de `{docs}/plano.md`, seguindo `{docs}/spec.md` e o PRD em `{docs}/prd.md`. A pasta de docs do PRD é `{docs}/`.

Rode os testes e o lint das partes que você mexer: {json.dumps(partes, ensure_ascii=False)}."""
    if retorno:
        base += f"\n\nA rodada anterior desta tarefa foi recusada. Corrija exatamente isto:\n{retorno}"
    return base


def _prompt_auditor(tarefa: tuple[str, str, bool], docs: str, diff: str, verificacoes: str) -> str:
    tid, titulo, _ = tarefa
    return f"""Audite a tarefa {tid} ("{titulo}") de `{docs}/plano.md`, contra `{docs}/spec.md` e `{docs}/prd.md`.

Verificações que o Jig já rodou:
{verificacoes}

Mudanças da tarefa:
{diff}"""


def _prompt_diagnostico(tarefa: tuple[str, str, bool], docs: str, historico: list[str]) -> str:
    tid, titulo, _ = tarefa
    pareceres = "\n\n---\n\n".join(historico)
    return f"""A tarefa {tid} ("{titulo}") de `{docs}/plano.md` foi recusada em todas as rodadas. Leia os pareceres abaixo e o código atual na worktree (só leitura), e diga em até 10 linhas: a causa raiz e a correção que o developer deve fazer.

Pareceres:
{pareceres}"""


def _texto_verificacoes(resultados: list[gitops.ResultadoComando]) -> str:
    if not resultados:
        return "(o projeto não tem comandos de testes ou lint configurados)"
    linhas = []
    for r in resultados:
        linhas.append(f"[{r.pasta}] {r.tipo}: `{r.comando}` → {'ok' if r.ok else 'FALHOU'}")
        if not r.ok:
            linhas.append(r.saida[-3000:])
    return "\n".join(linhas)


# ---------------------------------------------------------------- execução de um PRD


class Pausa(Exception):
    """Para o turno sem estacionar a feature (quota, janela, pedido de parada)."""


class Estacionar(Exception):
    """A feature não pode seguir sem a pessoa: vai para o INBOX, com a pendência tipada (hitl.py)."""

    def __init__(self, motivo: str, pendencia: dict | None = None):
        super().__init__(motivo)
        self.pendencia = pendencia


@dataclass
class _Contexto:
    """O PRD em execução, para as sessões montarem o handoff quando trocam de provedor."""

    prd_id: str
    branch: str
    wt: Path
    docs: str
    estado: EstadoPrd
    tarefa: tuple[str, str] | None = None


@dataclass
class Turno:
    raiz: Path
    cfg: dict
    registro: Callable
    quota: Quota
    rodar_sessao: RodarSessao
    sem_pr: bool = False
    # provedores sem quota neste `jig run` (compartilhado entre projetos)
    esgotados: set[str] = field(default_factory=set)
    projeto: str = ""
    _ctx: _Contexto | None = None

    def __post_init__(self) -> None:
        if self.projeto:  # todo evento deste turno leva o projeto
            bruto, nome = self.registro, self.projeto

            def registro(texto: str, **dados):
                dados.setdefault("projeto", nome)
                return bruto(texto, **dados)

            self.registro = registro

    @property
    def partes(self) -> list[dict]:
        return self.cfg.get("partes") or []

    def _avisar(self, evento: str, titulo: str, texto: str, abrir: str | None = None, urgente: bool = False) -> None:
        notificacao.avisar(titulo, texto, abrir, urgente, cfg=self.cfg, evento=evento)

    def _inbox_uri(self) -> str:
        return (self.raiz / ".jig" / "INBOX.md").resolve().as_uri()

    def _teto_atingido(self) -> str | None:
        teto = float(self.cfg["quota"].get("teto_semanal", 0.6))
        if self.quota.rejeitado:
            return "limite da assinatura Claude atingido"
        if self.quota.semanal is not None and self.quota.semanal >= teto:
            return f"quota semanal em {self.quota.semanal:.0%}, teto de {teto:.0%}"
        return None

    def _sem_saida(self) -> list[str]:
        """Papéis que não têm nenhum provedor disponível agora."""
        presos = []
        for papel in SECOES_PAPEL:
            m = modelo_do_papel(self.cfg, papel)
            opcoes = [m.provider] + ([m.fallback_provider] if m.tem_fallback else [])
            if all(p in self.esgotados for p in opcoes):
                presos.append(papel)
        return presos

    def checar_limites(self) -> None:
        if arquivo_parar().exists():
            raise Pausa("parada pedida (jig parar)")
        if not dentro_da_janela(self.cfg["quota"].get("janela", "")):
            raise Pausa("fora da janela configurada")
        motivo = self._teto_atingido()
        if motivo and "anthropic" not in self.esgotados:
            self.esgotados.add("anthropic")
            self.registro(f"{motivo}: o Claude fica de fora pelo resto do turno")
            self._avisar("quota", "Claude fora do turno", f"{motivo}; seguindo nos outros provedores")
        if motivo and self._sem_saida():
            raise Pausa(motivo)
        if not arquivo_trava().exists():
            criar_trava()
        renovar_trava(forcar=True)

    def _alvos(self, papel: str, estado: EstadoPrd) -> list[tuple[str, str]]:
        """(provider, modelo) na ordem de tentativa: a troca de harness do PRD, se houver; senão o
        modelo do papel e o fallback."""
        override = (estado.harness_override or {}).get(papel)
        if override:
            alvo = config.alvo_no_harness(self.cfg, papel, override)
            if alvo is not None:
                return [alvo]
        m = modelo_do_papel(self.cfg, papel)
        alvos = [(m.provider, m.model)]
        if m.tem_fallback and (m.fallback_provider, m.fallback_model) != alvos[0]:
            alvos.append((m.fallback_provider, m.fallback_model))
        return alvos

    def _trocar(self, papel: str, de: str, para: str, motivo: str, estado: EstadoPrd, prd_id: str, automatico: bool) -> dict | None:
        c = self._ctx
        h = troca.aplicar(self.raiz, self.projeto, prd_id, papel, de, para, motivo, estado, self.registro,
                          wt=c.wt if c else None, docs=c.docs if c else "")
        if automatico:
            self._avisar("troca", f"{prd_id}: {papel} trocou de harness",
                         f"{troca.NOMES.get(de, de)} → {troca.NOMES.get(para, para)} ({motivo.removeprefix('automático: ')})")
        return h

    def _trocas_pedidas(self, prd_id: str, estado: EstadoPrd) -> None:
        """Aplica as trocas manuais pedidas enquanto o PRD rodava (valem a partir desta sessão)."""
        for pedido in troca.pendentes(self.raiz, prd_id):
            papel, para = pedido.get("papel"), pedido.get("para")
            de = troca.harness_atual(self.cfg, estado, papel)
            if papel and para and para != de:
                self._trocar(papel, de, para, pedido.get("motivo") or "manual", estado, prd_id, automatico=False)

    async def sessao(
        self,
        papel: str,
        prompt: str,
        wt: Path,
        prd_id: str,
        estado: EstadoPrd,
        retomar: bool = False,
        com_handoff: str | None = None,
        tarefa: str = "",
        rodada: int | None = None,
        rotulo: str = "",
        **kw,
    ) -> Resposta:
        """Roda o papel no harness da vez. Erro do harness (sobrecarga, 429, 5xx, credencial,
        indisponível, sem quota) depois das novas tentativas troca o papel para o outro harness
        configurado, com handoff; sem para onde ir, sem quota pausa e o resto estaciona.

        Cada tentativa é uma sessão do Jig, com `sessao_inicio` e `sessao_fim` no log."""
        self.checar_limites()
        self._trocas_pedidas(prd_id, estado)
        tentados: set[tuple[str, str]] = set()
        if com_handoff and handoffmod.aberto(self.raiz, prd_id, papel) is None:
            atual = troca.harness_atual(self.cfg, estado, papel)
            c = self._ctx
            handoffmod.criar(self.raiz, self.projeto, prd_id, papel, atual, atual, com_handoff, estado,
                             c.wt if c else wt, c.docs if c else "")
        ultima_causa = ""
        while True:
            todos = self._alvos(papel, estado)
            alvos = [a for a in todos if a not in tentados]
            disponiveis = [a for a in alvos if a[0] not in self.esgotados]
            if not disponiveis:
                if any(a[0] in self.esgotados for a in todos) or not ultima_causa:
                    raise Pausa(f"limite de quota atingido ({papel} sem provedor disponível)")
                raise Estacionar(ultima_causa)
            provider, modelo = disponiveis[0]
            harness = harness_de(provider)
            pulados = [a for a in alvos if a[0] in self.esgotados]
            if pulados and not (estado.harness_override or {}).get(papel):
                # o harness do papel está sem quota neste turno: troca para o PRD inteiro, com handoff
                de = harness_de(pulados[0][0])
                if de != harness:
                    self._trocar(papel, de, harness, f"automático: {troca.NOMES.get(de, de)} sem quota", estado, prd_id, True)
            tentados.add((provider, modelo))
            # Sessões nunca atravessam provedores: o papel só retoma uma sessão do mesmo provedor e modelo.
            resume = estado.sessao(papel, provider, modelo) if retomar else None
            regras = regrasmod.para_prompt(self.raiz, papel)
            sid = novo_id_sessao()
            h = handoffmod.aberto(self.raiz, prd_id, papel)
            mem = self._memoria(papel, prd_id, tarefa, h)
            liberadas = skillsmod.permitidas(self.cfg, papel, self.raiz)
            _, texto = camadas.montar(papel, self.raiz, prompt, regras, mem.texto, liberadas)
            pedido = Pedido(
                papel, texto, wt, prd_id,
                resume=resume,
                provider=provider, modelo=modelo or None,
                permissao=self.cfg["execucao"].get("permissao", "bypassPermissions"),
                projeto=self.projeto, sessao=sid, skills=liberadas,
                observar=lambda d, sid=sid: memoria.checkpoint(
                    self.raiz, prd_id, {"tipo": "ferramenta", "sessao": sid, "papel": papel, "tarefa": tarefa, **d}),
                **kw,
            )
            self.registro(
                f"começou · {pedido.harness} · {modelo or 'modelo do Claude Code'}" + (f" · {rotulo}" if rotulo else ""),
                prd=prd_id, papel=papel, tipo="sessao_inicio", sessao=pedido.sessao, harness=pedido.harness,
                modelo=modelo or "", tarefa=tarefa, rodada=rodada, rotulo=rotulo, handoff=mem.handoff, memoria_tokens=mem.tokens,
                regras=[x["id"] for x in regras],
            )
            if h and mem.handoff:
                handoffmod.entregar(self.raiz, h, sid, pedido.harness)
            for linha in mem.descricao():
                self.registro(linha, prd=prd_id, papel=papel, sessao=sid, tipo="memoria")
            semanal_antes = self.quota.semanal
            r = await self.rodar_sessao(pedido, self.quota)
            r.sessao = pedido.sessao
            r.modelo = r.modelo or modelo or ""
            self._fim_sessao(pedido, r, semanal_antes)
            salvar_quota(self.quota)
            sem_quota = r.sem_quota or r.tipo_erro == erros.QUOTA
            if sem_quota:
                self.esgotados.add(provider)
                estado.provedores_esgotados = sorted(self.esgotados)
            if r.erro or sem_quota:
                causa = f"{papel} ({pedido.harness} · {r.modelo or 'modelo do Claude Code'}): {r.erro or 'sem quota'}"
                if r.tipo_erro and r.tipo_erro != erros.DESCONHECIDO:
                    causa += f" [{r.tipo_erro}]"
                ultima_causa = causa
                if sem_quota or r.tipo_erro in erros.DO_HARNESS:
                    outro = self._outro_harness(papel, harness, tentados)
                    if outro is not None:
                        motivo = f"automático: {troca.NOMES.get(harness, harness)} {erros.descrever(r.tipo_erro, r.erro or '')}"
                        self._trocar(papel, harness, outro, motivo, estado, prd_id, automatico=True)
                        continue
                    if sem_quota:
                        continue  # sem outro harness: o laço pausa o turno
                raise Estacionar(causa)
            estado.guardar_sessao(papel, provider, modelo, r.session_id)
            self._guardar_resumo(papel, r, estado, prd_id, tarefa, rodada, pedido.harness)
            return r

    def _outro_harness(self, papel: str, atual: str, tentados: set[tuple[str, str]]) -> str | None:
        """O outro harness configurado para o papel (modelo ou fallback), se houver e não tiver falhado agora."""
        m = modelo_do_papel(self.cfg, papel)
        candidatos = [(m.provider, m.model)] + ([(m.fallback_provider, m.fallback_model)] if m.tem_fallback else [])
        for provider, modelo in candidatos:
            h = harness_de(provider)
            if h != atual and (provider, modelo) not in tentados and provider not in self.esgotados:
                return h
        return None

    def _memoria(self, papel: str, prd_id: str, tarefa: str, handoff: dict | None = None) -> memoria.Resumo:
        """O resumo do início da sessão (handoff aberto + páginas que interessam à tarefa)."""
        arquivos: list[str] = []
        if self._ctx is not None and tarefa.startswith("T"):
            arquivos = memoria.arquivos_da_tarefa(_ler(self._ctx.wt / self._ctx.docs / "plano.md"), tarefa)
        try:
            return memoria.resumo(self.raiz, papel, prd_id, tarefa, arquivos, handoff=handoff)
        except Exception as e:  # a memória nunca derruba uma sessão
            self.registro(f"memória indisponível: {e}", prd=prd_id, papel="jig")
            return memoria.Resumo()

    def _guardar_resumo(self, papel, r: Resposta, estado: EstadoPrd, prd_id: str, tarefa: str, rodada, harness: str) -> None:
        if papel not in ("developer", "tech-lead"):
            return
        res = memoria.extrair_resumo(r.texto) or memoria.extrair_resumo(r.texto_sessao)
        if not res:
            if not r.erro:  # sessão que terminou normalmente, mas sem o bloco: fica visível no log
                self.registro("terminou sem o bloco RESUMO (a memória não guardou esta sessão)", prd=prd_id, papel=papel,
                              tipo="resumo_ausente", sessao=r.sessao, tarefa=tarefa)
            return
        estado.resumos = (estado.resumos + [{**res, "papel": papel, "tarefa": tarefa, "rodada": rodada, "sessao": r.sessao,
                                              "harness": harness, "em": datetime.now().isoformat(timespec="seconds")}])[-20:]
        if papel == "tech-lead" and res.get("aprendi"):
            for item in re.split(r"\s*;\s+", res["aprendi"]):
                memoria.anotar_aprendizado(self.raiz, item, prd_id)

    def _falhou(self, estado: EstadoPrd, wt: Path, docs: str, tid: str, rodada: int, erro: str, prd_id: str, sessao: str) -> None:
        """Rodada que falhou: entra no estado (para o handoff) e fica esperando a próxima passar (armadilha)."""
        erro = erro.strip()
        estado.falhas = (estado.falhas + [{"tarefa": tid, "rodada": rodada, "erro": erro[:300], "sessao": sessao}])[-30:]
        arquivos = [a for a in gitops.arquivos_alterados(wt) if not a.startswith(docs)]
        if arquivos:
            estado.falha_pendente = {"tarefa": tid, "rodada": rodada, "erro": erro.splitlines()[0][:200] if erro else "", "arquivos": arquivos[:5]}

    def _resolveu(self, estado: EstadoPrd, tid: str, prd_id: str) -> None:
        """A rodada passou depois de uma falha: vira linha em armadilhas.md (e talvez uma regra proposta)."""
        f = estado.falha_pendente
        estado.falha_pendente = None
        if not f or f.get("tarefa") != tid or not f.get("erro"):
            return
        feito = next((x.get("feito", "") for x in reversed(estado.resumos) if x.get("tarefa") == tid and x.get("papel") == "developer"), "")
        memoria.anotar_armadilha(self.raiz, f["arquivos"], f["erro"], feito, prd_id, tid)
        for arquivo, prds in memoria.armadilhas_repetidas(self.raiz).items():
            ja = any((p.extras or {}).get("arquivo") == arquivo for p in regrasmod.propostas(self.raiz, so_abertas=False))
            if ja or any(f"`{arquivo}`" in r.texto for r in regrasmod.todas(self.raiz)):
                continue
            linhas = [l for l in memoria.linhas_pagina(self.raiz, "armadilhas") if f"`{arquivo}`" in l]
            p = regrasmod.registrar_proposta(
                self.raiz, f"Antes de mexer em `{arquivo}`, confira as armadilhas conhecidas: {linhas[-1].lstrip('- ')}",
                ["developer"], f"armadilha repetida em {', '.join(prds)}", motivo="armadilha", extras={"arquivo": arquivo},
            )
            self.registro(f"regra proposta {p.id}: armadilha repetida em {arquivo}", prd=prd_id, papel="jig",
                          tipo="regra_proposta", regra=p.id, papeis=p.papeis)

    def _fim_sessao(self, pedido: Pedido, r: Resposta, semanal_antes: float | None) -> None:
        texto = f"terminou · {r.minutos:.0f} min · {r.tokens / 1000:.0f}k tokens · {pedido.harness} · {r.modelo or '?'}"
        if pedido.harness == CLAUDE_CODE and (semanal_antes is not None or self.quota.semanal is not None):
            texto += f" · semana {_pct(semanal_antes)} → {_pct(self.quota.semanal)}"
        erro = r.erro or ("sem quota" if r.sem_quota else "")
        if erro:
            texto += f" · erro: {resumir_erro(erro, 120)}"
        self.registro(
            texto, prd=pedido.prd, papel=pedido.papel, tipo="sessao_fim", sessao=pedido.sessao,
            harness=pedido.harness, modelo=r.modelo, tokens=r.tokens, tokens_entrada=r.tokens_entrada,
            tokens_cache=r.tokens_cache, tokens_saida=r.tokens_saida, minutos=r.minutos,
            resultado="erro" if erro else "ok", erro=resumir_erro(erro), tipo_erro=r.tipo_erro or "",
            provider=pedido.provider, regras_citadas=regrasmod.citadas(r.texto),
            sessao_harness=r.session_id or "",  # liga a sessão do Jig à do harness (custo pelo tokscale)
        )

    def _corpo_pr(self, p: prdmod.Prd, estado: EstadoPrd, lista: list[tuple[str, str, bool]], nota: str = "") -> str:
        itens = "\n".join(
            f"- [{'x' if t in estado.feitas else ' '}] {t}: {titulo}" + (" (pulada por você)" if t in estado.puladas else "")
            for t, titulo, _ in lista
        )
        decisoes = "\n".join(f"- {d}" for d in estado.decisoes) or "- nenhuma"
        corpo = (
            f"PR aberto pelo **Jig** a partir do {p.id}. Spec, plano e PRD em `docs/jig/{p.id}/`.\n\n"
            f"## Tarefas\n{itens}\n\n## Decisões do advisor\n{decisoes}\n"
        )
        if nota:
            corpo += f"\n## Situação\n{nota}\n"
        return corpo

    def _veredito(self, papel: str, r: Resposta, aprovado: bool | None, tarefa: str, prd_id: str,
                  sessao: str | None = None, rodada: int | None = None) -> None:
        """Evento `veredito`. `sessao` é a sessão julgada (a do developer, no caso do auditor);
        sem ela, a própria sessão do papel. O painel marca essa sessão como "falhou" se reprovada."""
        resultado = "bloqueio" if aprovado is None else ("aprovado" if aprovado else "reprovado")
        porque = motivo(r.texto)
        self.registro(
            f"veredito: {resultado}" + (f" ({tarefa})" if tarefa else "") + (f": {porque}" if porque else ""),
            prd=prd_id, papel=papel, tipo="veredito", resultado=resultado, tarefa=tarefa, rodada=rodada,
            sessao=sessao or r.sessao, sessao_papel=r.sessao, motivo=porque,
        )

    def _so_leitura(self, wt: Path, retrato: dict, papel: str, prd_id: str, permitido: str | None = None) -> None:
        """Desfaz o que um papel sem escrita (ou com escrita restrita) mexeu fora do permitido."""
        desfeitos = gitops.restaurar(wt, retrato, permitido)
        if desfeitos:
            self.registro(f"{papel} alterou o que não podia; desfeito: {', '.join(desfeitos[:10])}", prd=prd_id, papel="jig")

    async def _techlead(self, p, wt, docs, estado, prompt, rotulo: str = "") -> list[tuple[str, str, bool]]:
        retrato = gitops.foto(wt)
        await self.sessao(
            "tech-lead", prompt, wt, p.id, estado, retomar=True,
            escrita_so_em=docs, ferramentas=LEITURA + ESCRITA, tarefa="spec", rotulo=rotulo,
        )
        self._so_leitura(wt, retrato, "tech-lead", p.id, permitido=docs)
        return tarefas(_ler(wt / docs / "plano.md"))

    async def _advisor(self, p, wt, prompt, estado, tarefa: str = "spec", rotulo: str = "") -> Resposta:
        retrato = gitops.foto(wt)
        r = await self.sessao("advisor", prompt, wt, p.id, estado, pode_escrever=False, ferramentas=LEITURA,
                              tarefa=tarefa, rotulo=rotulo)
        self._so_leitura(wt, retrato, "advisor", p.id)
        return r

    async def _fase_spec(self, p, wt, docs, estado, prd_texto, log) -> list[tuple[str, str, bool]]:
        lista = tarefas(_ler(wt / docs / "plano.md"))
        resposta = estado.resposta if (estado.resposta or {}).get("alvo") == "spec" else None
        if resposta:
            estado.resposta = None
            estado.salvar(self.raiz, p.id)
        if resposta and resposta["acao"] == "aprovar" and lista:
            log("spec aprovada por você, sem nova revisão", "jig")
            estado.decisoes.append("spec aprovada por você, apesar do parecer do advisor")
            _anotar(wt / docs / "decisoes.md", "Spec aprovada pelo dono do projeto", resposta.get("texto") or "Aprovada como está.")
            return lista
        if resposta and resposta["acao"] == "orientar" and lista:
            log("refazendo a spec com a sua resposta", "tech-lead")
            _anotar(wt / docs / "decisoes.md", "Resposta do dono do projeto", resposta["texto"])
            lista = await self._techlead(p, wt, docs, estado, _prompt_resposta_spec(docs, resposta), rotulo="sua resposta")
        elif lista and (wt / docs / "spec.md").exists():
            log("reaproveitando spec e plano da tentativa anterior", "tech-lead")
        else:
            lista = await self._techlead(p, wt, docs, estado, _prompt_techlead(prd_texto, docs, self.partes), rotulo="spec")
        if not lista:
            raise Estacionar("o tech-lead não produziu um plano no formato `- [ ] T1: título`")
        log(f"spec e plano: {len(lista)} tarefa(s)", "tech-lead")
        estado.salvar(self.raiz, p.id)

        rev = await self._advisor(p, wt, _prompt_revisao_spec(prd_texto, docs), estado, rotulo="revisão")
        self._veredito("advisor", rev, veredito(rev.texto), "spec", p.id)
        if not veredito(rev.texto):
            log("reprovou a spec; o tech-lead corrige uma vez", "advisor")
            _anotar(wt / docs / "decisoes.md", "Revisão da spec (reprovada)", rev.texto)
            lista = await self._techlead(p, wt, docs, estado, _prompt_correcao_spec(docs, rev.texto), rotulo="correção")
            if not lista:
                raise Estacionar("o plano corrigido ficou sem tarefas no formato `- [ ] T1: título`")
            estado.decisoes.append("spec revisada uma vez a pedido do advisor")
            estado.salvar(self.raiz, p.id)
            rev = await self._advisor(p, wt, _prompt_revisao_spec(prd_texto, docs), estado, rotulo="2ª revisão")
            self._veredito("advisor", rev, veredito(rev.texto), "spec", p.id)
            if not veredito(rev.texto):
                _anotar(wt / docs / "decisoes.md", "Segunda revisão da spec (reprovada)", rev.texto)
                raise Estacionar(
                    "O advisor reprovou a spec mesmo após a correção do tech-lead.\n\nParecer:\n" + rev.texto.strip()[:2000],
                    hitl.spec_reprovada(rev.texto),
                )
        estado.decisoes.append("spec e plano aprovados pelo advisor")
        _anotar(wt / docs / "decisoes.md", "Revisão da spec (aprovada)", rev.texto)
        return lista

    async def executar(self, caminho_prd: Path) -> str:
        p = prdmod.ler(caminho_prd)
        try:
            estado = EstadoPrd.carregar(self.raiz, p.id)
        except EstadoCorrompido as e:
            prdmod.mudar_status(caminho_prd, "estacionado")
            _inbox(self.raiz, p.id, str(e))
            self.registro(f"estacionado: {e}", prd=p.id, papel="jig", tipo="estacionado", pendencia=hitl.erro(str(e)))
            self._avisar("estacionado", f"{p.id} estacionado", str(e), abrir=self._inbox_uri(), urgente=True)
            return "estacionado"
        base = self.cfg["projeto"].get("branch_principal") or "main"
        github = (self.cfg["projeto"].get("github") or "").strip()
        usar_pr = bool(github) and not self.sem_pr
        branch = f"jig/{p.id}"
        docs = f"docs/jig/{p.id}"
        log = lambda texto, papel="jig": self.registro(texto, prd=p.id, papel=papel)  # noqa: E731

        prdmod.mudar_status(caminho_prd, "em-execucao")
        lista: list[tuple[str, str, bool]] = []
        wt = self.raiz
        try:
            wt = gitops.preparar_worktree(self.raiz, p.id, base)
            log(f"worktree {wt} na branch {branch}")
            ligados = gitops.ligar_ambientes(self.raiz, wt, self.partes)
            if ligados:
                log("ambientes ligados do repositório principal: " + ", ".join(ligados))
            self._ctx = _Contexto(p.id, branch, wt, docs, estado)
            memoria.anotar_comandos_do_config(self.raiz, self.partes)
            (wt / docs).mkdir(parents=True, exist_ok=True)
            (wt / docs / "prd.md").write_text(caminho_prd.read_text(encoding="utf-8-sig") + _respostas_no_prd(estado), encoding="utf-8")
            prd_texto = (wt / docs / "prd.md").read_text(encoding="utf-8")

            if estado.fase == "spec":
                lista = await self._fase_spec(p, wt, docs, estado, prd_texto, log)
                gitops.commit(wt, f"docs({p.id}): spec e plano\n\nGerado pelo Jig.")
                estado.fase = "tarefas"
                estado.salvar(self.raiz, p.id)
                if usar_pr:
                    gitops.push(wt, branch)
                    estado.pr = gitops.criar_pr(wt, base, branch, f"{p.id}: {p.titulo}", self._corpo_pr(p, estado, lista))
                    log(f"PR em rascunho: {estado.pr}")
                    estado.salvar(self.raiz, p.id)

            lista = tarefas(_ler(wt / docs / "plano.md"))
            if (estado.resposta or {}).get("acao") == "pular":
                alvo = estado.resposta["alvo"]
                estado.puladas.append(alvo)
                estado.resposta = None
                if estado.tarefa_ativa == alvo:
                    estado.limpar_tarefa()
                estado.salvar(self.raiz, p.id)
                log(f"{alvo} pulada por você")
            elif (estado.resposta or {}).get("acao") == "retomar":
                estado.resposta = None
                estado.salvar(self.raiz, p.id)
            for tarefa in lista:
                tid, titulo, _ = tarefa
                if tid in estado.feitas or tid in estado.puladas:
                    continue
                log(f"{tid}: {titulo}")
                await self._fazer_tarefa(p, wt, docs, tarefa, estado)
                _marcar_feita(wt / docs / "plano.md", tid)
                sha = gitops.commit(wt, f"feat({p.id}): {tid} — {titulo}\n\nGerado pelo Jig.")
                estado.feitas.append(tid)
                estado.limpar_tarefa()
                estado.salvar(self.raiz, p.id)
                log(f"commit {sha or '(sem mudanças)'} · quota semana {_pct(self.quota.semanal)}")
                if usar_pr:
                    gitops.push(wt, branch)
                    gitops.atualizar_pr(wt, estado.pr, self._corpo_pr(p, estado, lista))

            estado.fase = "fim"
            estado.harness_override = {}  # a troca de harness vale até o fim do PRD
            handoffmod.descartar_abertos(self.raiz, p.id)
            estado.salvar(self.raiz, p.id)
            if usar_pr:
                if not estado.pr:  # o GitHub foi configurado depois (pendência sem-github)
                    gitops.push(wt, branch)
                    estado.pr = gitops.criar_pr(wt, base, branch, f"{p.id}: {p.titulo}", self._corpo_pr(p, estado, lista))
                    estado.salvar(self.raiz, p.id)
                gitops.atualizar_pr(wt, estado.pr, self._corpo_pr(p, estado, lista, "Todas as tarefas aprovadas. Pronto para a sua revisão."))
                prdmod.mudar_status(caminho_prd, "pr-aberto")
                self.registro(f"pronto para revisão: {estado.pr}", prd=p.id, papel="jig", tipo="pr_pronto", url=estado.pr)
                self._avisar("pr", f"{p.id} pronto para revisão", p.titulo, abrir=estado.pr or None)
                return "pr-aberto"
            prdmod.mudar_status(caminho_prd, "estacionado")
            _inbox(self.raiz, p.id, f"Todas as tarefas prontas na branch `{branch}`, mas sem GitHub configurado não abri PR.")
            estado.pendencia = hitl.sem_github(branch)
            estado.salvar(self.raiz, p.id)
            self.registro(f"estacionado: pronto na branch {branch}, sem GitHub", prd=p.id, papel="jig", tipo="estacionado",
                          pendencia=estado.pendencia)
            self._avisar("pr", f"{p.id} pronto na branch", f"{p.titulo} · branch {branch} (sem PR)", abrir=self._inbox_uri())
            return "estacionado"

        except Pausa as e:
            estado.salvar(self.raiz, p.id)
            prdmod.mudar_status(caminho_prd, "pronto")  # volta para a fila e retoma de onde parou
            log(f"pausado: {e}")
            raise
        except (Estacionar, gitops.ErroGit) as e:
            return self._estacionar(p, caminho_prd, estado, wt, usar_pr, lista, str(e), log, getattr(e, "pendencia", None))
        except Exception as e:  # erro inesperado: não derruba o turno, estaciona com o detalhe
            detalhe = traceback.format_exc()
            self.registro(f"erro inesperado: {type(e).__name__}: {e}", prd=p.id, papel="jig", traceback=detalhe)
            return self._estacionar(
                p, caminho_prd, estado, wt, usar_pr, lista,
                f"Erro inesperado no Jig ({type(e).__name__}: {e}). Detalhe no log de ~/.jig/logs.", log,
            )
        except BaseException as e:  # Ctrl+C ou cancelamento: devolve o PRD para a fila e sai
            estado.salvar(self.raiz, p.id)
            prdmod.mudar_status(caminho_prd, "pronto")
            log(f"interrompido ({type(e).__name__}): o PRD volta para a fila")
            raise
        finally:
            self._ctx = None

    def _estacionar(self, p, caminho_prd, estado, wt, usar_pr, lista, motivo, log, pendencia: dict | None = None) -> str:
        onde = {"fase": estado.fase, "tarefa": estado.tarefa_ativa or ("spec" if estado.fase == "spec" else ""),
                "rodada": estado.rodada_atual if estado.tarefa_ativa else None}
        estado.pendencia = pendencia or hitl.erro(motivo, onde)
        estado.salvar(self.raiz, p.id)
        prdmod.mudar_status(caminho_prd, "estacionado")
        _inbox(self.raiz, p.id, motivo)
        if usar_pr and estado.pr:
            try:
                gitops.atualizar_pr(wt, estado.pr, self._corpo_pr(p, estado, lista, f"Estacionado: {motivo}"))
            except Exception:
                pass
        self.registro(f"estacionado: {motivo}", prd=p.id, papel="jig", tipo="estacionado", pendencia=estado.pendencia)
        primeira = next((l for l in motivo.splitlines() if l.strip()), motivo)
        self._avisar("estacionado", f"{p.id} estacionado", primeira, abrir=self._inbox_uri(), urgente=True)
        return "estacionado"

    async def _fazer_tarefa(self, p, wt: Path, docs: str, tarefa, estado: EstadoPrd) -> None:
        rodadas = int(self.cfg["execucao"].get("rodadas", 3))
        tid = tarefa[0]
        retomada = estado.tarefa_ativa == tid
        if not retomada:
            estado.limpar_tarefa()
            estado.tarefa_ativa = tid
        if self._ctx:
            self._ctx.tarefa = (tid, tarefa[1])
        resposta = estado.resposta if (estado.resposta or {}).get("alvo") == tid else None
        if resposta and resposta["acao"] == "orientar":
            # as rodadas recomeçam do zero, com a orientação da pessoa
            estado.rodada_atual, estado.historico_rodadas = 1, []
            estado.ultimo_retorno = f"Orientação do dono do projeto (siga à risca; vale mais que os pareceres anteriores):\n{resposta['texto']}"
            estado.resposta = None
            estado.salvar(self.raiz, p.id)
            _anotar(wt / docs / "decisoes.md", f"Sua orientação na {tid}", resposta["texto"])
            self.registro(f"{tid}: recomeçando com a sua orientação", prd=p.id, papel="jig")
        retorno = estado.ultimo_retorno
        historico = list(estado.historico_rodadas)
        handoff_pendente = "retomando uma tarefa interrompida" if retomada and gitops.tem_mudancas_codigo(wt, docs) else None
        if retomada:
            self.registro(f"{tid}: retomando na rodada {estado.rodada_atual}", prd=p.id, papel="jig")

        def guardar(rodada: int) -> None:
            estado.rodada_atual, estado.ultimo_retorno, estado.historico_rodadas = rodada, retorno, list(historico)
            estado.salvar(self.raiz, p.id)

        rodada = max(1, estado.rodada_atual)
        diag_pendente: str | None = None
        diag_texto = ""
        while rodada <= rodadas + 1:  # a última só acontece depois do diagnóstico do advisor
            guardar(rodada)
            if rodada == rodadas + 1 and not (retorno or "").startswith("Diagnóstico do advisor"):
                diag = await self._advisor(p, wt, _prompt_diagnostico(tarefa, docs, historico), estado, tarefa=tid, rotulo="diagnóstico")
                if diag.texto.strip().upper().startswith("BLOQUEIO"):
                    self._veredito("advisor", diag, None, tid, p.id)
                    _anotar(wt / docs / "decisoes.md", f"Diagnóstico da {tid}", diag.texto)
                    raise Estacionar(f"{tid}: {diag.texto.strip()[:600]}",
                                     hitl.tarefa_bloqueada(tid, tarefa[1], diag.texto, rodadas, bloqueio=True))
                estado.decisoes.append(f"{tid}: última rodada com o diagnóstico do advisor")
                retorno = f"Diagnóstico do advisor (última chance):\n{diag.texto}"
                diag_pendente = diag_texto = diag.texto  # anotado em decisoes.md só depois do developer
                guardar(rodada)

            dev = await self.sessao(
                "developer", _prompt_developer(tarefa, docs, self.partes, retorno), wt, p.id, estado,
                retomar=True, com_handoff=handoff_pendente, escrita_proibida=[docs], tarefa=tid, rodada=rodada,
            )
            handoff_pendente = None
            estado.salvar(self.raiz, p.id)

            if diag_pendente:
                _anotar(wt / docs / "decisoes.md", f"Diagnóstico da {tid}", diag_pendente)
                diag_pendente = None

            if not gitops.tem_mudancas_codigo(wt, docs):
                self.registro(f"{tid}: o developer não alterou nada (rodada {rodada})", prd=p.id, papel="jig", tipo="verificacao",
                              ok=False, tarefa=tid, rodada=rodada, sessao=dev.sessao, saida="nenhum arquivo alterado")
                estado.falhas = (estado.falhas + [{"tarefa": tid, "rodada": rodada, "erro": "o developer não alterou nada", "sessao": dev.sessao}])[-30:]
                retorno = "Nenhum arquivo foi alterado. Implemente a tarefa."
                historico.append(f"Rodada {rodada}: o developer não alterou nada.")
                rodada += 1
                continue

            verificacoes = gitops.rodar_verificacoes(wt, self.partes, enquanto=renovar_trava)
            texto_verif = _texto_verificacoes(verificacoes)
            passou = all(v.ok for v in verificacoes)
            self.registro(
                f"verificações {'ok' if passou else 'falharam'} (rodada {rodada})", prd=p.id, papel="jig", tipo="verificacao",
                ok=passou, tarefa=tid, rodada=rodada, sessao=dev.sessao, saida=_primeiras_linhas(verificacoes),
            )
            memoria.checkpoint(self.raiz, p.id, {"tipo": "verificacao", "sessao": dev.sessao, "tarefa": tid, "rodada": rodada,
                                                  "ok": passou, "saida": _primeiras_linhas(verificacoes, 4)})
            if passou:
                for v in verificacoes:
                    memoria.anotar_comando_que_passou(self.raiz, v.tipo, v.pasta, v.comando, p.id)
            else:
                self._falhou(estado, wt, docs, tid, rodada, _erro_da_verificacao(verificacoes), p.id, dev.sessao)
                retorno = f"As verificações falharam:\n{texto_verif}"
                historico.append(f"Rodada {rodada}: verificações falharam.\n{texto_verif[-1500:]}")
                rodada += 1
                continue

            retrato = gitops.foto(wt)
            aud = await self.sessao(
                "auditor", _prompt_auditor(tarefa, docs, gitops.diff(wt), texto_verif), wt, p.id, estado,
                retomar=True, pode_escrever=False, ferramentas=LEITURA, tarefa=tid, rodada=rodada,
            )
            self._so_leitura(wt, retrato, "auditor", p.id)
            self._veredito("auditor", aud, veredito(aud.texto), tid, p.id, sessao=dev.sessao, rodada=rodada)
            memoria.checkpoint(self.raiz, p.id, {"tipo": "veredito", "sessao": aud.sessao, "papel": "auditor", "tarefa": tid,
                                                  "rodada": rodada, "ok": veredito(aud.texto)})
            if veredito(aud.texto):
                self.registro(f"{tid} aprovada", prd=p.id, papel="auditor")
                self._resolveu(estado, tid, p.id)
                estado.salvar(self.raiz, p.id)
                return
            self._falhou(estado, wt, docs, tid, rodada, "auditor: " + (motivo(aud.texto) or hitl.primeira_frase(aud.texto, 200)), p.id, dev.sessao)
            self.registro(f"{tid} reprovada (rodada {rodada})", prd=p.id, papel="auditor")
            retorno = aud.texto
            historico.append(f"Rodada {rodada}: auditor reprovou.\n{aud.texto[-2000:]}")
            rodada += 1

        guardar(rodada)
        parecer = (historico[-1] if historico else "") + (f"\n\nDiagnóstico do advisor:\n{diag_texto}" if diag_texto else "")
        raise Estacionar(f"{tid} reprovada em todas as rodadas, inclusive depois do diagnóstico do advisor",
                         hitl.tarefa_bloqueada(tid, tarefa[1], parecer, rodadas, bloqueio=False))


# ---------------------------------------------------------------- auxiliares


def _respostas_no_prd(estado: EstadoPrd) -> str:
    """As respostas do dono do projeto entram no PRD que os agentes leem."""
    linhas = [f"- {r['alvo']}: {r.get('pergunta') or r['rotulo']} → {r['texto']}" for r in estado.respostas if r.get("texto")]
    return "\n\n## Decisões do dono do projeto\n\n" + "\n".join(linhas) + "\n" if linhas else ""


def novo_id_sessao() -> str:
    return "s" + uuid.uuid4().hex[:8]


def _erro_da_verificacao(resultados: list[gitops.ResultadoComando]) -> str:
    """A linha de erro mais útil do primeiro comando que falhou (a última que parece erro, senão a última)."""
    falha = next((r for r in resultados if not r.ok), None)
    if falha is None:
        return ""
    linhas = [l.strip() for l in (falha.saida or "").splitlines() if l.strip()]
    erros = [l for l in linhas if re.search(r"error|erro|failed|falhou|exception|assert", l, re.IGNORECASE)]
    melhor = (erros or linhas or [f"{falha.tipo} falhou"])[-1]
    return f"{falha.tipo} falhou: {melhor[:200]}"


def _primeiras_linhas(resultados: list[gitops.ResultadoComando], n: int = 8) -> str:
    """As primeiras linhas da saída do primeiro comando que falhou (vazio se tudo passou)."""
    falha = next((r for r in resultados if not r.ok), None)
    if falha is None:
        return ""
    linhas = [l for l in (falha.saida or "").splitlines() if l.strip()]
    return "\n".join([f"[{falha.pasta}] {falha.tipo}: {falha.comando}"] + linhas[:n])


def _ler(caminho: Path) -> str:
    return caminho.read_text(encoding="utf-8") if caminho.exists() else ""


def _pct(valor: float | None) -> str:
    return "?" if valor is None else f"{valor:.0%}"


def _marcar_feita(plano: Path, tid: str) -> None:
    texto = _ler(plano)
    novo = re.sub(rf"^(\s*-\s*)\[ \](\s*{tid}\b)", r"\1[x]\2", texto, count=1, flags=re.MULTILINE)
    plano.write_text(novo, encoding="utf-8")


def _anotar(arquivo: Path, titulo: str, texto: str) -> None:
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    with arquivo.open("a", encoding="utf-8") as f:
        f.write(f"## {titulo} ({datetime.now():%d/%m %H:%M})\n\n{texto.strip()}\n\n")


def _inbox(raiz: Path, prd_id: str, motivo: str) -> None:
    caminho = raiz / ".jig" / "INBOX.md"
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("a", encoding="utf-8") as f:
        f.write(f"\n## {prd_id} — {datetime.now():%d/%m %H:%M}\n\n{motivo}\n")


def resumo_bloqueados(bloqueados: list[dict]) -> str:
    """'PRD-006 e PRD-007 esperam o merge do PR de PRD-005; PRD-008 espera o de PRD-004'."""
    por_dep: dict[str, list[str]] = {}
    outros: list[str] = []
    for b in bloqueados:
        nome = b["prd"].split("/")[-1]
        if b.get("dep"):
            por_dep.setdefault(b["dep"], []).append(nome)
        else:
            outros.append(f"{nome} ({b['motivo']})")
    partes = []
    for dep, ids in por_dep.items():
        lista = ids[0] if len(ids) == 1 else ", ".join(ids[:-1]) + " e " + ids[-1]
        partes.append(f"{lista} {'espera' if len(ids) == 1 else 'esperam'} o merge do PR de {dep}")
    return "; ".join(partes + outros)


def dependencias_ok(raiz: Path, p: prdmod.Prd, backlog: Path) -> tuple[bool, str]:
    for dep in p.meta.get("depende_de") or []:
        caminho = prdmod.encontrar(backlog, str(dep))
        if caminho is None:
            return False, f"depende de {dep}, que não está no backlog"
        if not gitops.pr_mergeado(raiz, f"jig/{dep}"):
            return False, f"esperando o merge do PR de {dep}"
    return True, ""


def chave_da_fila(p: prdmod.Prd) -> tuple:
    """(ordem ou infinito, prioridade, id). `ordem` é opcional no frontmatter; responder põe no topo."""
    try:
        ordem = float(p.meta["ordem"])
    except (KeyError, TypeError, ValueError):
        ordem = float("inf")
    try:
        prioridade = int(p.meta.get("prioridade", 3))
    except (TypeError, ValueError):
        prioridade = 3
    return (ordem, prioridade, p.id)


def fila(raiz: Path) -> list[Path]:
    """PRDs prontos (inclui os pausados, que voltam como pronto), na ordem da fila."""
    backlog = raiz / ".jig" / "backlog"
    # Um PRD em "em-execucao" quando nenhum turno está rodando ficou órfão (queda, Ctrl+C):
    # volta para a fila e retoma do estado salvo.
    prds = [p for p in prdmod.listar(backlog) if p.status in ("pronto", "em-execucao")]
    prds.sort(key=chave_da_fila)
    return [p.caminho for p in prds]


def reordenar(raiz: Path, ids: list[str]) -> None:
    """Grava `ordem` 1..n nos PRDs na ordem dada (o painel arrasta com ↑/↓)."""
    backlog = raiz / ".jig" / "backlog"
    for n, prd_id in enumerate(ids, start=1):
        caminho = prdmod.encontrar(backlog, prd_id)
        if caminho is not None:
            prdmod.mudar_campo(caminho, "ordem", n)


# ---------------------------------------------------------------- o turno inteiro


async def rodar_turno(
    rodar_sessao: RodarSessao,
    registro: Callable,
    projeto: str | None = None,
    max_prds: int | None = None,
    sem_pr: bool = False,
) -> dict:
    """Passa por todos os projetos registrados (ou um só) até a fila acabar ou um limite parar."""
    from jig import config, registro as reg

    if trava_ativa():
        raise RuntimeError("já existe um `jig run` rodando nesta máquina (veja `jig status`)")
    criar_trava()
    arquivo_parar().unlink(missing_ok=True)
    registro("começou o turno" + (f" (só {projeto})" if projeto else ""), tipo="turno_inicio", projeto=projeto or "")

    quota = Quota()
    esgotados: set[str] = set()
    cfg_aviso: dict | None = None  # o último config lido decide se o fim do turno avisa
    resumo: dict = {"pr-aberto": [], "estacionado": [], "pausa": "", "pulados": [], "bloqueados": []}
    feitos = 0
    try:
        for proj in reg.listar():
            if projeto and proj["nome"] != projeto:
                continue
            raiz = Path(proj["caminho"])
            if not (raiz / ".jig" / "config.toml").exists():
                registro(f"projeto {proj['nome']} sem .jig/config.toml, pulado")
                continue
            cfg = config.carregar(raiz)
            cfg_aviso = cfg
            turno = Turno(raiz, cfg, registro, quota, rodar_sessao, sem_pr, esgotados, projeto=proj["nome"])
            backlog = raiz / ".jig" / "backlog"
            for caminho in fila(raiz):
                if max_prds is not None and feitos >= max_prds:
                    return resumo
                p = prdmod.ler(caminho)
                ok, motivo = dependencias_ok(raiz, p, backlog)
                if not ok:
                    registro(f"pulado: {motivo}", prd=p.id)
                    resumo["pulados"].append(p.id)
                    dep = re.search(r"\b(PRD-\d+)\b", motivo)
                    resumo["bloqueados"].append({"prd": f"{proj['nome']}/{p.id}", "motivo": motivo,
                                                 "dep": dep.group(1) if dep and "merge" in motivo else ""})
                    continue
                turno.checar_limites()
                situacao = await turno.executar(caminho)
                resumo.setdefault(situacao, []).append(f"{proj['nome']}/{p.id}")
                feitos += 1
        if feitos == 0 and resumo["bloqueados"]:
            n = len(resumo["bloqueados"])
            registro(f"nada para rodar: {n} PRD{'s' if n > 1 else ''} pronto{'s' if n > 1 else ''}, mas "
                     f"{resumo_bloqueados(resumo['bloqueados'])}. Faça o merge para liberar.",
                     tipo="fila_bloqueada", bloqueados=resumo["bloqueados"])
        elif feitos == 0:
            registro("nada na fila: nenhum PRD com status pronto")
        return resumo
    except Pausa as e:
        resumo["pausa"] = str(e)
        return resumo
    except Exception as e:
        resumo["erro"] = f"{type(e).__name__}: {e}"
        registro(f"erro no turno: {resumo['erro']}", traceback=traceback.format_exc())
        return resumo
    finally:
        soltar_trava()
        arquivo_parar().unlink(missing_ok=True)
        registro(
            f"fim do turno: {len(resumo['pr-aberto'])} PR(s), {len(resumo['estacionado'])} estacionado(s)"
            + (f", parou por: {resumo['pausa']}" if resumo["pausa"] else "")
            + (f", erro: {resumo['erro']}" if resumo.get("erro") else "")
            + f" · quota semana {_pct(quota.semanal)}"
            + (f" · sem quota: {', '.join(sorted(esgotados))}" if esgotados else ""),
            tipo="turno_fim", projeto=projeto or "",
            motivo=resumo["pausa"] or resumo.get("erro") or (
                ("esperando merge" if resumo["bloqueados"] else "fila vazia") if feitos == 0 else "fila terminou"),
            prs=resumo["pr-aberto"], estacionados=resumo["estacionado"], bloqueados=resumo["bloqueados"],
        )
        if not feitos and not resumo["pausa"] and not resumo.get("erro") and resumo["bloqueados"]:
            notificacao.avisar("Nada para rodar", resumo_bloqueados(resumo["bloqueados"]) + ".", urgente=False,
                               cfg=cfg_aviso, evento="fim")
        if feitos or resumo["pausa"] or resumo.get("erro"):  # turno que não fez nada não incomoda
            partes = [f"{len(resumo['pr-aberto'])} PR(s)", f"{len(resumo['estacionado'])} estacionado(s)"]
            if resumo["pausa"]:
                partes.append(f"parou: {resumo['pausa']}")
            if resumo.get("erro"):
                partes.append(f"erro: {resumo['erro']}")
            notificacao.avisar("Fim do turno", " · ".join(partes), urgente=bool(resumo.get("erro")),
                               cfg=cfg_aviso, evento="fim")
