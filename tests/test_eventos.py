"""Eventos estruturados: tipo, projeto, harness, modelo e tokens separados."""

import anyio

from jig import executor
from jig.runtime import claude as rclaude, opencode as roc
from jig.runtime.base import Feed, Resposta, harness_de

from test_executor import Roteiro, projeto  # noqa: F401


def _rodar_eventos(roteiro, **kw):
    eventos = []
    resumo = anyio.run(lambda: executor.rodar_turno(roteiro, lambda t, **d: eventos.append({"texto": t, **d}), sem_pr=True, **kw))
    return resumo, eventos


def _tipo(eventos, tipo):
    return [e for e in eventos if e.get("tipo") == tipo]


class ComTokens(Roteiro):
    async def __call__(self, pedido, quota):
        r = await super().__call__(pedido, quota)
        r.tokens, r.tokens_entrada, r.tokens_cache, r.tokens_saida = 1500, 1000, 300, 200
        r.minutos, r.modelo = 2.5, "claude-sonnet-5-5"
        return r


def test_turno_registra_sessoes_com_projeto_harness_e_tokens(projeto):
    resumo, eventos = _rodar_eventos(ComTokens())
    assert _tipo(eventos, "turno_inicio") and _tipo(eventos, "turno_fim")
    assert _tipo(eventos, "turno_fim")[0]["motivo"] == "fila terminou"
    inicios, fins = _tipo(eventos, "sessao_inicio"), _tipo(eventos, "sessao_fim")
    assert [e["papel"] for e in inicios] == ["tech-lead", "advisor", "developer", "auditor", "developer", "auditor"]
    assert len(fins) == len(inicios)
    assert {e["sessao"] for e in inicios} == {e["sessao"] for e in fins}
    for e in inicios + fins:
        assert e["projeto"] == "app" and e["harness"] == "claude-code"
    fim = fins[0]
    assert (fim["tokens"], fim["tokens_entrada"], fim["tokens_cache"], fim["tokens_saida"]) == (1500, 1000, 300, 200)
    assert fim["modelo"] == "claude-sonnet-5-5" and fim["resultado"] == "ok" and fim["minutos"] == 2.5
    dev = [e for e in inicios if e["papel"] == "developer"]
    assert dev[0]["tarefa"] == "T1" and dev[0]["rodada"] == 1
    assert inicios[0]["tarefa"] == "spec" and inicios[1]["rotulo"] == "revisão"


def test_verificacao_e_veredito_apontam_a_sessao_do_developer(projeto):
    _, eventos = _rodar_eventos(Roteiro(auditor=["falta teste\nVEREDITO: REPROVADO", "VEREDITO: APROVADO"]))
    dev = [e["sessao"] for e in _tipo(eventos, "sessao_inicio") if e["papel"] == "developer"]
    verifs = _tipo(eventos, "verificacao")
    assert verifs[0]["ok"] and verifs[0]["sessao"] == dev[0] and verifs[0]["tarefa"] == "T1"
    vered = [e for e in _tipo(eventos, "veredito") if e["papel"] == "auditor"]
    assert vered[0]["resultado"] == "reprovado" and vered[0]["sessao"] == dev[0] and vered[0]["rodada"] == 1
    assert vered[1]["resultado"] == "aprovado" and vered[1]["sessao"] == dev[1]
    spec = [e for e in _tipo(eventos, "veredito") if e["papel"] == "advisor"]
    assert spec[0]["resultado"] == "aprovado" and spec[0]["tarefa"] == "spec"


def test_estacionado_e_erro_de_sessao(projeto):
    class Quebra(Roteiro):
        async def __call__(self, pedido, quota):
            if pedido.papel == "tech-lead":
                return Resposta(erro="credencial expirada", tipo_erro="autenticacao")
            return await super().__call__(pedido, quota)

    _, eventos = _rodar_eventos(Quebra())
    fim = _tipo(eventos, "sessao_fim")[0]
    assert fim["resultado"] == "erro" and fim["erro"] == "credencial expirada"
    est = _tipo(eventos, "estacionado")[0]
    assert est["pendencia"]["tipo"] == "erro" and "credencial expirada" in est["pendencia"]["parecer"]
    assert est["projeto"] == "app" and est["pendencia"]["sugestao"] == "retomar"


def test_tokens_do_agent_sdk_separados():
    uso = {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 20}
    assert rclaude.tokens_do_uso(uso) == (135, 10, 120, 5)
    assert rclaude.tokens_do_uso(None) == (0, None, None, None)


def test_tokens_do_opencode_separados():
    tokens = {"input": 10, "output": 5, "reasoning": 3, "cache": {"read": 50, "write": 7}}
    assert roc.tokens_da_mensagem(tokens) == (75, 10, 57, 8)
    assert roc.tokens_da_mensagem({"total": 42}) == (42, None, None, None)


def test_feed_de_ferramenta_leva_sessao_e_alvo():
    eventos = []
    feed = Feed(lambda t, **d: eventos.append({"texto": t, **d}), "PRD-1", "developer", "app", "s1")
    feed.ferramenta("Edit app.py", "Edit", "app.py")
    feed.ferramenta("Edit app.py", "Edit", "app.py")
    feed.fechar()
    assert eventos[0] == {"texto": "Edit app.py", "prd": "PRD-1", "papel": "developer", "projeto": "app", "sessao": "s1",
                          "tipo": "ferramenta", "ferramenta": "Edit", "alvo": "app.py", "ok": True}
    assert "mais 1" in eventos[1]["texto"]


def test_alvo_das_ferramentas(tmp_path):
    assert rclaude._alvo("Bash", {"command": "pytest -q"}, tmp_path) == "pytest -q"
    assert rclaude._alvo("Edit", {"file_path": str(tmp_path / "a" / "b.py")}, tmp_path) == "a/b.py"
    part = {"tool": "edit", "state": {"status": "running", "input": {"filePath": str(tmp_path / "x.py")}}}
    assert roc.alvo_ferramenta(part, tmp_path) == "x.py"


def test_harness_pelo_provedor():
    assert harness_de("anthropic") == "claude-code"
    assert harness_de("google") == "opencode" and harness_de("databricks") == "opencode"


def test_reprovacao_registra_o_motivo_na_sessao_julgada(projeto):
    _, eventos = _rodar_eventos(Roteiro(auditor=[
        "Achados:\n- o teste não cobre parcelas\nMOTIVO: falta teste para a soma das parcelas\nVEREDITO: REPROVADO",
        "VEREDITO: APROVADO"]))
    vered = [e for e in _tipo(eventos, "veredito") if e["papel"] == "auditor"]
    assert vered[0]["motivo"] == "falta teste para a soma das parcelas"
    assert "falta teste para a soma das parcelas" in vered[0]["texto"]


def test_motivo_sem_a_linha_usa_o_trecho_antes_do_veredito():
    assert executor.motivo("Olhei tudo.\n\n- **Faltou** tratar o estorno\n- e o chargeback\nVEREDITO: REPROVADO") == \
        "Faltou tratar o estorno e o chargeback"
    assert executor.motivo("BLOQUEIO: precisa de dependência nova") == "precisa de dependência nova"
    assert executor.motivo("") == ""
    assert len(executor.motivo("MOTIVO: " + "x" * 500)) <= executor.MOTIVO_MAX + 1


def test_fala_vai_para_o_log_e_so_aparece_no_terminal_com_detalhe():
    eventos = []
    feed = Feed(lambda t, **d: eventos.append({"texto": t, **d}), "PRD-001", "developer", "loja", "s1")
    feed.fala("  Vou ler o parser antes de mexer.  ")
    feed.fala("")
    feed.fala("y" * 5000, mostrar=True)
    assert [e["tipo"] for e in eventos] == ["fala", "fala"]
    assert eventos[0]["texto"] == "Vou ler o parser antes de mexer." and eventos[0]["quieto"] is True
    assert eventos[1]["quieto"] is False and eventos[1]["texto"].endswith("…") and len(eventos[1]["texto"]) <= 701


def test_sessao_sem_resumo_fica_visivel_no_log(projeto):
    _, eventos = _rodar_eventos(Roteiro())  # o developer do roteiro responde só "implementei"
    ausentes = _tipo(eventos, "resumo_ausente")
    assert ausentes and all(e["papel"] in ("developer", "tech-lead") for e in ausentes)
