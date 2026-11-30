"""O que é comum a qualquer runtime de agente: o pedido, a resposta, a quota e o feed."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

PAPEIS = ("tech-lead", "advisor", "developer", "auditor")

# Harness: quem roda a sessão. O Claude Code (Agent SDK) roda o provedor anthropic; o OpenCode roda o resto.
CLAUDE_CODE = "claude-code"
OPENCODE = "opencode"
HARNESSES = (CLAUDE_CODE, OPENCODE)


def harness_de(provider: str) -> str:
    return CLAUDE_CODE if provider == "anthropic" else OPENCODE


def resumir_erro(texto: str | None, limite: int = 160) -> str:
    """Primeira linha não vazia do erro, curta, para eventos e cascata."""
    linha = next((l.strip() for l in (texto or "").splitlines() if l.strip()), "")
    return linha[:limite]


@dataclass
class Quota:
    """Último retrato da quota da assinatura Claude, vindo dos rate_limit_event."""

    semanal: float | None = None
    cinco_horas: float | None = None
    volta_semanal: int | None = None
    volta_cinco_horas: int | None = None
    rejeitado: bool = False

    def atualizar(self, info: dict) -> None:
        janelas = info.get("unifiedWindows") or {}
        if isinstance(janelas, dict):
            sete = janelas.get("seven_day") or {}
            cinco = janelas.get("five_hour") or {}
            if sete.get("utilization") is not None:
                self.semanal = float(sete["utilization"])
                self.volta_semanal = sete.get("resetsAt")
            if cinco.get("utilization") is not None:
                self.cinco_horas = float(cinco["utilization"])
                self.volta_cinco_horas = cinco.get("resetsAt")
        tipo, util = info.get("rateLimitType"), info.get("utilization")
        if util is not None and tipo == "seven_day":
            self.semanal = float(util)
        if util is not None and tipo == "five_hour":
            self.cinco_horas = float(util)
        self.rejeitado = info.get("status") == "rejected"


@dataclass
class Pedido:
    papel: str
    prompt: str
    cwd: Path
    prd: str = ""
    resume: str | None = None
    pode_escrever: bool = True
    escrita_so_em: str | None = None
    # pastas relativas à worktree onde este papel não escreve (ex.: .claude, docs/jig/<PRD>)
    escrita_proibida: list[str] = field(default_factory=list)
    ferramentas: list[str] | None = None  # None = ferramentas padrão do runtime
    provider: str = "anthropic"
    modelo: str | None = None
    permissao: str = "bypassPermissions"
    max_turnos: int | None = None
    projeto: str = ""  # nome do projeto, para os eventos
    sessao: str = ""  # id da sessão no Jig (não o do harness), para os eventos
    observar: Callable[[dict], None] | None = None  # recebe cada uso de ferramenta (checkpoints da memória)
    skills: list[str] | None = None  # skills que o papel pode usar; None = todas as do projeto

    @property
    def harness(self) -> str:
        return harness_de(self.provider)


@dataclass
class Resposta:
    texto: str = ""
    texto_sessao: str = ""  # tudo que o agente escreveu na sessão, em ordem (o RESUMO pode não estar no fim)
    session_id: str | None = None
    erro: str | None = None
    tipo_erro: str | None = None  # um de runtime.erros.TIPOS
    sem_quota: bool = False
    bloqueios: list[str] = field(default_factory=list)
    tokens: int = 0
    # separados quando o harness informa; None = só o total é conhecido
    tokens_entrada: int | None = None
    tokens_cache: int | None = None
    tokens_saida: int | None = None
    minutos: float = 0.0
    provider: str = ""
    modelo: str = ""  # o nome real do modelo usado, quando o harness informa
    sessao: str = ""  # id da sessão no Jig

    def somar_tokens(self, outra: "Resposta") -> None:
        self.tokens += outra.tokens
        for campo in ("tokens_entrada", "tokens_cache", "tokens_saida"):
            valor = getattr(outra, campo)
            if valor is not None:
                setattr(self, campo, (getattr(self, campo) or 0) + valor)


def caminho_curto(caminho: str, cwd: Path) -> str:
    """`C:\\...\\worktrees\\PRD-001\\agent\\app.py` vira `agent/app.py`; bibliotecas viram `[lib] pacote/x.py`."""
    texto = str(caminho).replace("\\", "/")
    for marca, rotulo in (("site-packages/", "[lib] "), ("node_modules/", "[npm] ")):
        if marca in texto:
            return rotulo + texto.split(marca, 1)[1]
    bases = [cwd]
    if cwd.parent.name == "worktrees" and len(cwd.parents) >= 3:
        bases.append(cwd.parents[2])  # o repositório principal, por trás da worktree
    for base in bases:
        prefixo = str(base).replace("\\", "/").rstrip("/") + "/"
        if texto.lower().startswith(prefixo.lower()):
            return texto[len(prefixo):]
        if texto.rstrip("/").lower() == prefixo.rstrip("/").lower():
            return "."
    return texto


FALA_MAX = 700  # caracteres de cada fala guardados no log


class Feed:
    """Mostra cada ação na hora e junta repetições seguidas numa linha "↳ mais N vezes"."""

    def __init__(self, registro: Callable, prd: str, papel: str, projeto: str = "", sessao: str = ""):
        self.registro, self.prd, self.papel = registro, prd, papel
        self.base = {k: v for k, v in (("projeto", projeto), ("sessao", sessao)) if v}
        self.ultimo, self.repeticoes = None, 0
        self.observar: Callable[[dict], None] | None = None
        self.falas: list[str] = []  # o texto completo de cada fala (o log guarda cortado)

    @classmethod
    def do_pedido(cls, registro: Callable, pedido: "Pedido") -> "Feed":
        feed = cls(registro, pedido.prd, pedido.papel, pedido.projeto, pedido.sessao)
        feed.observar = pedido.observar
        return feed

    def __call__(self, texto: str, **dados) -> None:
        if texto == self.ultimo:
            self.repeticoes += 1
            return
        self.fechar()
        self.ultimo = texto
        self.registro(texto, prd=self.prd, papel=self.papel, **self.base, **dados)

    def ferramenta(self, texto: str, ferramenta: str, alvo: str, ok: bool = True) -> None:
        if self.observar:
            try:
                self.observar({"ferramenta": ferramenta, "alvo": alvo, "ok": ok})
            except Exception:  # a memória nunca derruba uma sessão
                pass
        self(texto, tipo="ferramenta", ferramenta=ferramenta, alvo=alvo, ok=ok)

    def fala(self, texto: str, mostrar: bool = False) -> None:
        """O que o agente escreve entre as ações (o raciocínio em voz alta). Vai sempre para o log,
        para o painel; no terminal, só com --detalhe."""
        texto = (texto or "").strip()
        if not texto:
            return
        self.falas.append(texto)
        if len(texto) > FALA_MAX:
            texto = texto[:FALA_MAX].rstrip() + "…"
        self.fechar()
        self.registro(texto, prd=self.prd, papel=self.papel, **self.base, tipo="fala", quieto=not mostrar)

    def fechar(self) -> None:
        if self.repeticoes:
            self.registro(f"  ↳ mais {self.repeticoes} vez(es)", prd=self.prd, papel=self.papel, **self.base)
        self.ultimo, self.repeticoes = None, 0


_Feed = Feed  # nome antigo
