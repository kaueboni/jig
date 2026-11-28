"""Pendência tipada, PERGUNTA/SUGESTAO e `jig responder`."""

import pytest
from typer.testing import CliRunner

from jig import hitl, prd
from jig.cli import app
from jig.estado import EstadoPrd
from jig.runtime.base import Resposta

from test_executor import Roteiro, projeto  # noqa: F401
from test_eventos import _rodar_eventos, _tipo
from test_v2 import SpecReprovada

BACKLOG = ".jig/backlog/PRD-001-carrinho.md"


class Bloqueia(Roteiro):
    """O auditor reprova a T1 sempre, e o diagnóstico do advisor bloqueia com PERGUNTA/SUGESTAO."""

    def __init__(self, **kw):
        super().__init__(auditor=["falta teste\nVEREDITO: REPROVADO"], **kw)
        self.advisor_diag = "BLOQUEIO: falta o segredo do gateway.\n\nPERGUNTA: Como testar sem o segredo?\nSUGESTAO: Use a fixture env_teste."


def test_bloqueio_vira_pendencia_tipada(projeto):
    _, eventos = _rodar_eventos(Bloqueia())
    pend = EstadoPrd.carregar(projeto, "PRD-001").pendencia
    assert pend["tipo"] == "tarefa-bloqueada" and pend["rotulo"] == "Tarefa bloqueada"
    assert pend["pergunta"] == "Como testar sem o segredo?"
    assert pend["acoes"][0]["id"] == "orientar" and pend["acoes"][0]["sugerido"] == "Use a fixture env_teste."
    assert pend["sugestao"] == "orientar" and pend["onde_parou"]["tarefa"] == "T1"
    assert "T1" in pend["contexto"] and "BLOQUEIO" in pend["parecer"]
    assert _tipo(eventos, "estacionado")[0]["pendencia"]["tipo"] == "tarefa-bloqueada"
    assert [e["resultado"] for e in _tipo(eventos, "veredito") if e["papel"] == "advisor"][-1] == "bloqueio"


def test_responder_orientar_recomeca_as_rodadas(projeto):
    _rodar_eventos(Bloqueia())
    r = CliRunner().invoke(app, ["responder", "PRD-001", "Leia o segredo de config.py"])
    assert r.exit_code == 0, r.output
    assert "topo da fila" in r.output
    meta = prd.ler(projeto / BACKLOG).meta
    assert meta["status"] == "pronto" and int(meta["ordem"]) <= 0
    estado = EstadoPrd.carregar(projeto, "PRD-001")
    assert estado.pendencia is None and estado.resposta["acao"] == "orientar"

    roteiro = Roteiro()
    resumo, eventos = _rodar_eventos(roteiro)
    dev = next(p for p in roteiro.pedidos if p.papel == "developer")
    assert "Leia o segredo de config.py" in dev.prompt
    assert resumo["estacionado"] == ["app/PRD-001"]  # sem GitHub: termina como sem-github
    estado = EstadoPrd.carregar(projeto, "PRD-001")
    assert estado.resposta is None and estado.feitas == ["T1", "T2"]
    assert estado.pendencia["tipo"] == "sem-github"
    # a resposta entrou no PRD que os agentes leem
    wt = projeto / ".jig" / "worktrees" / "PRD-001"
    assert "Leia o segredo de config.py" in (wt / "docs/jig/PRD-001/prd.md").read_text(encoding="utf-8")


def test_responder_sem_texto_mostra_a_pendencia(projeto):
    _rodar_eventos(Bloqueia())
    r = CliRunner().invoke(app, ["responder", "PRD-001"])
    assert r.exit_code == 0 and "Como testar sem o segredo?" in r.output and "--acao pular" in r.output


def test_responder_pular_segue_para_a_proxima(projeto):
    _rodar_eventos(Bloqueia())
    assert CliRunner().invoke(app, ["responder", "app/PRD-001", "--acao", "pular"]).exit_code == 0
    roteiro = Roteiro()
    _rodar_eventos(roteiro)
    estado = EstadoPrd.carregar(projeto, "PRD-001")
    assert estado.puladas == ["T1"] and estado.feitas == ["T2"]
    assert roteiro.chamadas.count("developer") == 1


def test_spec_reprovada_e_aprovada_pela_pessoa(projeto):
    _rodar_eventos(SpecReprovada(["VEREDITO: REPROVADO", "Faltam regras.\nPERGUNTA: Cancelados entram?\nSUGESTAO: Não.\nVEREDITO: REPROVADO"]))
    pend = EstadoPrd.carregar(projeto, "PRD-001").pendencia
    assert pend["tipo"] == "spec-reprovada" and pend["pergunta"] == "Cancelados entram?"
    assert {a["id"] for a in pend["acoes"]} == {"orientar", "aprovar"}
    assert CliRunner().invoke(app, ["responder", "PRD-001", "--acao", "aprovar"]).exit_code == 0
    roteiro = Roteiro()
    _rodar_eventos(roteiro)
    assert roteiro.chamadas[:1] == ["developer"]  # sem tech-lead nem nova revisão


def test_spec_reprovada_orientada_refaz_com_a_resposta(projeto):
    _rodar_eventos(SpecReprovada(["VEREDITO: REPROVADO", "PERGUNTA: Cancelados entram?\nVEREDITO: REPROVADO"]))
    assert CliRunner().invoke(app, ["responder", "PRD-001", "Só pagos."]).exit_code == 0
    roteiro = Roteiro()
    _rodar_eventos(roteiro)
    assert roteiro.chamadas[:2] == ["tech-lead", "advisor"]
    assert "Só pagos." in roteiro.pedidos[0].prompt and "Cancelados entram?" in roteiro.pedidos[0].prompt


def test_erro_vira_pendencia_e_retomar_continua(projeto):
    class Quebra(Roteiro):
        quebrou = False

        async def __call__(self, pedido, quota):
            if pedido.papel == "developer" and not Quebra.quebrou:
                Quebra.quebrou = True
                return Resposta(erro="credencial expirada", tipo_erro="autenticacao")
            return await super().__call__(pedido, quota)

    _rodar_eventos(Quebra())
    pend = EstadoPrd.carregar(projeto, "PRD-001").pendencia
    assert pend["tipo"] == "erro" and pend["onde_parou"]["tarefa"] == "T1"
    assert [a.get("comando") for a in pend["acoes"]] == [None, "jig doctor"]
    r = CliRunner().invoke(app, ["responder", "PRD-001", "--acao", "doctor"])
    assert r.exit_code == 1 and "jig doctor" in r.output
    assert CliRunner().invoke(app, ["responder", "PRD-001", "--acao", "retomar"]).exit_code == 0
    roteiro = Roteiro()
    _rodar_eventos(roteiro)
    assert roteiro.chamadas[0] == "developer"
    assert EstadoPrd.carregar(projeto, "PRD-001").feitas == ["T1", "T2"]


def test_responder_registra_evento(projeto):
    _rodar_eventos(Bloqueia())
    eventos = []
    local = hitl.localizar("PRD-001")
    hitl.responder(local, "pular", registro=lambda t, **d: eventos.append(d))
    assert eventos[0]["tipo"] == "resposta" and eventos[0]["acao"] == "pular" and eventos[0]["alvo"] == "T1"
    assert eventos[0]["projeto"] == "app"


def test_responder_valida(projeto):
    local = hitl.localizar("PRD-001")
    with pytest.raises(hitl.RespostaInvalida, match="não está esperando"):
        hitl.responder(local, "orientar", "x")
    _rodar_eventos(Bloqueia())
    with pytest.raises(hitl.RespostaInvalida, match="não vale aqui"):
        hitl.responder(local, "aprovar")
    with pytest.raises(hitl.RespostaInvalida, match="não está no backlog"):
        hitl.localizar("PRD-099")


def test_extrair_pergunta_sem_as_linhas_usa_a_primeira_frase():
    assert hitl.extrair_pergunta("VEREDITO: REPROVADO\n\nA spec ignora cancelados. E mais.") == ("A spec ignora cancelados.", "")
    assert hitl.extrair_pergunta("**PERGUNTA:** Pode? \n**SUGESTAO:** Sim.") == ("Pode?", "Sim.")
    assert hitl.primeira_frase("BLOQUEIO: falta o segredo do gateway") == "falta o segredo do gateway"
