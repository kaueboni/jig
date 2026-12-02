"""O servidor do painel: segurança local, leituras e ações."""

import http.client
import json
import threading

import anyio
import pytest

from jig import eventos, executor, painel, prd, regras
from jig.estado import EstadoPrd

from test_executor import Roteiro, projeto  # noqa: F401
from test_hitl import Bloqueia


@pytest.fixture
def srv(projeto):
    s = painel.servidor(0)
    t = threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    yield s
    s.shutdown()
    s.server_close()


def _pedir(s, metodo, caminho, corpo=None, token=True, host=None, cabecalhos=None):
    porta = s.server_address[1]
    c = http.client.HTTPConnection("127.0.0.1", porta, timeout=10)
    h = {"Host": host or f"127.0.0.1:{porta}"}
    if token:
        h["X-Jig-Token"] = s.token if token is True else token
    if corpo is not None:
        h["Content-Type"] = "application/json"
    h.update(cabecalhos or {})
    c.request(metodo, caminho, body=json.dumps(corpo) if corpo is not None else None, headers=h)
    r = c.getresponse()
    dados = r.read()
    c.close()
    try:
        return r.status, json.loads(dados), dict(r.getheaders())
    except json.JSONDecodeError:
        return r.status, dados.decode("utf-8"), dict(r.getheaders())


def _turno(roteiro):
    anyio.run(lambda: executor.rodar_turno(roteiro, eventos.Registro(mostrar=None), sem_pr=True))


def test_pagina_leva_o_token_e_nao_tem_cors(srv):
    status, html, h = _pedir(srv, "GET", "/", token=False)
    assert status == 200 and srv.token in html
    assert h["Cache-Control"] == "no-store" and "Access-Control-Allow-Origin" not in h
    assert "frame-ancestors 'none'" in h["Content-Security-Policy"]
    assert _pedir(srv, "GET", "/app.js", token=False)[0] == 200


def test_host_estranho_ou_sem_token_recebe_403(srv):
    porta = srv.server_address[1]
    assert _pedir(srv, "GET", "/", host=f"evil.com:{porta}", token=False)[0] == 403
    assert _pedir(srv, "GET", "/api/retrato", host=f"evil.com:{porta}")[0] == 403
    assert _pedir(srv, "GET", "/api/retrato", host="127.0.0.1:1")[0] == 403
    assert _pedir(srv, "GET", "/api/retrato", token=False)[0] == 403
    assert _pedir(srv, "GET", "/api/retrato", token="errado")[0] == 403
    assert _pedir(srv, "POST", "/api/parar", {}, token=False)[0] == 403
    assert _pedir(srv, "POST", "/api/visto", {"ids": ["x"]}, cabecalhos={"Origin": "http://evil.com"})[0] == 403
    assert _pedir(srv, "GET", "/api/retrato", host=f"localhost:{porta}")[0] == 200
    assert _pedir(srv, "DELETE", "/api/retrato")[0] == 403


def test_leituras(srv, projeto, monkeypatch):
    from jig import tokscale

    monkeypatch.setattr(tokscale.shutil, "which", lambda nome: None)  # não roda o tokscale real no teste
    _turno(Roteiro())
    status, dados, _ = _pedir(srv, "GET", "/api/retrato")
    assert status == 200 and dados["prds"][0]["key"] == "app/PRD-001"
    status, dados, _ = _pedir(srv, "GET", "/api/eventos?desde=0")
    assert status == 200 and dados["eventos"] and dados["desde"] > 0
    sid = next(e["sessao"] for e in dados["eventos"] if e.get("tipo") == "sessao_inicio")
    assert _pedir(srv, "GET", f"/api/eventos?sessao={sid}")[1]["eventos"][0]["tipo"] == "sessao_inicio"
    assert _pedir(srv, "GET", "/api/tokens?dias=7")[1]["dias"]
    tks = _pedir(srv, "GET", "/api/tokscale?dias=7&forcar=1")[1]
    assert len(tks["dias"]) == 7 and tks["disponivel"] is False and tks["dica"]
    assert "developer" in _pedir(srv, "GET", "/api/agentes?projeto=app")[1]["papeis"]
    assert _pedir(srv, "GET", "/api/regras")[0] == 200
    assert _pedir(srv, "GET", "/api/memoria?projeto=app")[1]["projeto"] == "app"
    assert _pedir(srv, "GET", "/api/memoria?projeto=nada")[0] == 404
    assert _pedir(srv, "GET", "/api/nada")[0] == 404


def test_responder_pelo_painel_igual_ao_cli(srv, projeto, monkeypatch):
    _turno(Bloqueia())
    propostas = []
    monkeypatch.setattr(painel, "_propor_em_segundo_plano", lambda local, r: propostas.append(r))
    status, dados, _ = _pedir(srv, "POST", "/api/responder", {"prd": "app/PRD-001", "acao": "orientar", "texto": "Use env_teste."})
    assert status == 200 and dados["resposta"]["acao"] == "orientar"
    p = prd.ler(projeto / ".jig/backlog/PRD-001-carrinho.md")
    assert p.status == "pronto" and int(p.meta["ordem"]) <= 0
    assert EstadoPrd.carregar(projeto, "PRD-001").resposta["texto"] == "Use env_teste."
    assert propostas and propostas[0]["texto"] == "Use env_teste."
    status, dados, _ = _pedir(srv, "POST", "/api/responder", {"prd": "app/PRD-001", "acao": "orientar", "texto": "de novo"})
    assert status == 400 and "não está esperando" in dados["erro"]


def test_regra_visto_trocar_ordem_e_fila(srv, projeto):
    p = regras.registrar_proposta(projeto, "Use centavos.", ["developer"], "resposta ao PRD-001 (T1)")
    status, dados, _ = _pedir(srv, "POST", "/api/regra", {"projeto": "app", "id": p.id, "acao": "aprovar",
                                                         "texto": "Valores em centavos (int).", "papeis": ["developer", "auditor"]})
    assert status == 200 and dados["regra"]["texto"] == "Valores em centavos (int)."
    assert _pedir(srv, "POST", "/api/regra", {"projeto": "app", "id": p.id, "acao": "aprovar"})[0] == 404

    assert _pedir(srv, "POST", "/api/visto", {"ids": ["pr:app/PRD-001"]})[0] == 200
    status, dados, _ = _pedir(srv, "POST", "/api/trocar", {"prd": "app/PRD-001", "papel": "developer", "para": "opencode"})
    assert status == 200 and dados["situacao"] == "aplicada" and dados["handoff"] is None
    assert EstadoPrd.carregar(projeto, "PRD-001").harness_override == {"developer": "opencode"}
    assert _pedir(srv, "POST", "/api/trocar", {"prd": "app/PRD-001", "para": "x"})[0] == 400

    from test_fila import _novo

    _novo(projeto, "PRD-002")
    status, dados, _ = _pedir(srv, "POST", "/api/ordem", {"prd": "app/PRD-002", "direcao": "cima"})
    assert status == 200 and dados["ordem"] == ["PRD-002", "PRD-001"]

    rasc = _novo(projeto, "PRD-003")
    prd.mudar_status(rasc, "rascunho")
    assert _pedir(srv, "POST", "/api/fila", {"prd": "app/PRD-003"})[0] == 200
    assert prd.ler(rasc).status == "pronto"


def test_rodar_e_parar(srv, monkeypatch):
    lancados = []
    monkeypatch.setattr(painel, "lancar_turno", lambda projeto=None: lancados.append(projeto) or {"pid": 1})
    assert _pedir(srv, "POST", "/api/rodar", {})[1] == {"pid": 1} and lancados == [None]
    assert _pedir(srv, "POST", "/api/parar", {})[0] == 409  # nenhum turno rodando
    executor.criar_trava()
    try:
        assert _pedir(srv, "POST", "/api/parar", {})[0] == 200
        assert executor.arquivo_parar().exists()
    finally:
        executor.soltar_trava()
        executor.arquivo_parar().unlink(missing_ok=True)


def test_lancar_turno_recusa_com_turno_rodando(projeto):
    executor.criar_trava()
    try:
        with pytest.raises(painel.ErroPedido, match="já existe"):
            painel.lancar_turno()
    finally:
        executor.soltar_trava()


def test_corpo_invalido(srv):
    porta = srv.server_address[1]
    c = http.client.HTTPConnection("127.0.0.1", porta, timeout=5)
    c.request("POST", "/api/visto", body=b"[1,2", headers={"Host": f"127.0.0.1:{porta}", "X-Jig-Token": srv.token})
    assert c.getresponse().status == 400
