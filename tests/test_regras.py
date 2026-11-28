"""Regras aprendidas: arquivo, proposta, aprovação, injeção, métricas e limite."""

import anyio
import pytest
from typer.testing import CliRunner

from jig import cli, config, regras
from jig.cli import app
from jig.runtime.base import Resposta

from test_eventos import _rodar_eventos, _tipo
from test_executor import Roteiro, projeto  # noqa: F401
from test_hitl import Bloqueia

ARQUIVO = """# Regras aprendidas

## R4 · developer, auditor
Leia segredos de config.py;
nos testes, use a fixture env_teste.
> origem: resposta ao PRD-003 (T3), 28/11/2026

## R5 · tech-lead (desativada)
Planos com no máximo 6 tarefas.
> origem: resposta ao PRD-001 (spec), 20/11/2026
"""


def test_ler_arquivo_de_regras(tmp_path):
    c = tmp_path / "regras.md"
    c.write_text(ARQUIVO, encoding="utf-8")
    r4, r5 = regras.ler_arquivo(c, "projeto")
    assert r4.id == "R4" and r4.papeis == ["developer", "auditor"] and r4.ativa
    assert r4.texto == "Leia segredos de config.py;\nnos testes, use a fixture env_teste."
    assert r4.origem == "resposta ao PRD-003 (T3), 28/11/2026"
    assert r5.papeis == ["tech-lead"] and not r5.ativa


def test_interpretar_a_sessao_de_proposta():
    assert regras.interpretar("REGRA: Use centavos.\nPAPEIS: developer, auditor") == ("Use centavos.", ["developer", "auditor"])
    assert regras.interpretar("REGRA: NENHUMA") is None
    assert regras.interpretar("nada a declarar") is None
    assert regras.interpretar("**REGRA:** Faça X.")[1] == ["tech-lead", "advisor", "developer", "auditor"]


def _propor(raiz, texto_sessao):
    pedidos = []

    async def sessao(pedido, quota):
        pedidos.append(pedido)
        return Resposta(texto_sessao)

    resposta = {"texto": "Leia o segredo de config.py", "alvo": "T1", "pergunta": "Como testar?"}
    p = anyio.run(lambda: regras.propor(raiz, "app", "PRD-001", resposta, config.carregar(raiz), sessao))
    return p, pedidos


def test_proposta_aprovacao_e_injecao(projeto):
    p, pedidos = _propor(projeto, "REGRA: Segredos vêm de config.py; nos testes, use env_teste.\nPAPEIS: developer")
    assert pedidos[0].papel == "advisor" and pedidos[0].ferramentas == [] and not pedidos[0].pode_escrever
    assert "Como testar?" in pedidos[0].prompt
    assert p.id == "R1" and p.papeis == ["developer"] and p.status == "proposta"
    assert [x.id for x in regras.propostas(projeto)] == ["R1"]
    assert regras.para_prompt(projeto, "developer") == []  # só vale depois de aprovada

    r = regras.aprovar(projeto, "R1", texto="Segredos vêm de agent/config.py.", papeis=["developer", "auditor"])
    assert r.escopo == "projeto" and regras.propostas(projeto) == []
    texto = regras.arquivo_projeto(projeto).read_text(encoding="utf-8")
    assert "## R1 · developer, auditor\nSegredos vêm de agent/config.py.\n> origem: resposta ao PRD-001 (T1)" in texto
    assert [x["id"] for x in regras.para_prompt(projeto, "auditor")] == ["R1"]

    roteiro = Roteiro()
    _, eventos = _rodar_eventos(roteiro)
    dev = next(x for x in roteiro.pedidos if x.papel == "developer")
    tl = next(x for x in roteiro.pedidos if x.papel == "tech-lead")
    assert "[R1] Segredos vêm de agent/config.py." in dev.prompt and "[R1]" not in tl.prompt
    ini = [e for e in _tipo(eventos, "sessao_inicio") if e["papel"] == "developer"]
    assert ini[0]["regras"] == ["R1"]


def test_proposta_nenhuma_e_descartar(projeto):
    p, _ = _propor(projeto, "REGRA: NENHUMA")
    assert p is None and regras.propostas(projeto) == []
    p, _ = _propor(projeto, "REGRA: Algo.\nPAPEIS: auditor")
    regras.descartar(projeto, p.id)
    assert regras.propostas(projeto) == [] and regras.propostas(projeto, so_abertas=False)[0].status == "descartada"
    with pytest.raises(KeyError):
        regras.aprovar(projeto, p.id)


def test_regra_global_vale_para_o_papel(projeto):
    p, _ = _propor(projeto, "REGRA: Commits pequenos.\nPAPEIS: tech-lead")
    regras.aprovar(projeto, p.id, escopo="global")
    assert regras.arquivo_global().exists()
    assert [r.escopo for r in regras.ativas_para(projeto, "tech-lead")] == ["global"]


def test_ids_unicos_entre_propostas_e_arquivos(projeto):
    a, _ = _propor(projeto, "REGRA: A.\nPAPEIS: developer")
    regras.aprovar(projeto, a.id)
    b, _ = _propor(projeto, "REGRA: B.\nPAPEIS: developer")
    assert (a.id, b.id) == ("R1", "R2")


def test_responder_propoe_regra(projeto, monkeypatch):
    _rodar_eventos(Bloqueia())
    chamadas = []

    def falsa(local, resposta):
        chamadas.append(resposta)
        return regras.registrar_proposta(local.raiz, "Segredos de config.py.", ["developer"], "resposta ao PRD-001 (T1)")

    monkeypatch.setattr(cli, "propor_regra", falsa)
    r = CliRunner().invoke(app, ["responder", "PRD-001", "Leia de config.py"])
    assert r.exit_code == 0 and "Regra proposta R1" in r.output and chamadas[0]["texto"] == "Leia de config.py"
    r = CliRunner().invoke(app, ["regras", "aprovar", "r1"])
    assert r.exit_code == 0 and "R1 aprovada" in r.output
    assert "R1 · projeto · developer" in CliRunner().invoke(app, ["regras", "listar"]).output


def test_responder_sem_texto_nao_propoe(projeto, monkeypatch):
    _rodar_eventos(Bloqueia())
    monkeypatch.setattr(cli, "propor_regra", lambda *a: pytest.fail("não devia propor"))
    assert CliRunner().invoke(app, ["responder", "PRD-001", "--acao", "pular"]).exit_code == 0


def test_metricas():
    ev = [
        {"tipo": "sessao_inicio", "sessao": "a", "regras": ["R1", "R2"], "tarefa": "T1", "rodada": 1, "prd": "P", "projeto": "x"},
        {"tipo": "sessao_fim", "sessao": "a", "resultado": "ok", "regras_citadas": ["R1"], "prd": "P", "projeto": "x"},
        {"tipo": "sessao_inicio", "sessao": "b", "regras": ["R1"], "tarefa": "T2", "rodada": 1, "prd": "P", "projeto": "x"},
        {"tipo": "sessao_fim", "sessao": "b", "resultado": "ok", "regras_citadas": ["R1"], "prd": "P", "projeto": "x"},
        {"tipo": "veredito", "sessao": "b", "resultado": "reprovado"},
        {"tipo": "sessao_inicio", "sessao": "c", "regras": ["R1"], "tarefa": "T3", "rodada": 2, "prd": "P", "projeto": "x"},
        {"tipo": "sessao_fim", "sessao": "c", "resultado": "ok", "regras_citadas": ["R1"], "prd": "P", "projeto": "x"},
    ]
    assert regras.metricas(ev) == {"R1": {"sessoes": 3, "evitadas": 1}, "R2": {"sessoes": 1, "evitadas": 0}}
    assert regras.citadas("segui [R4] e [R12], de novo [R4]") == ["R4", "R12"]


def test_limite_por_papel(projeto, monkeypatch):
    monkeypatch.setattr(regras, "LIMITE_POR_PAPEL", 1)
    for letra in "AB":
        p, _ = _propor(projeto, f"REGRA: {letra}.\nPAPEIS: auditor")
        regras.aprovar(projeto, p.id)
    assert regras.excesso(projeto) == {"auditor": 2}
