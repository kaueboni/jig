"""Tokscale: custo estimado de cada sessão do Jig, pelo ID (opcional)."""

import json
import subprocess

import pytest

from jig import doctor, tokscale

RELATORIO = {"groupBy": "client,session,model", "entries": [
    {"client": "claude", "sessionId": "abc", "model": "claude-opus-5-5", "input": 100, "output": 50, "cacheRead": 1000,
     "cacheWrite": 200, "reasoning": 10, "messageCount": 3, "cost": 1.25},
    {"client": "claude", "sessionId": "abc", "model": "claude-haiku-5-5", "input": 1, "output": 1, "cacheRead": 0,
     "cacheWrite": 0, "reasoning": 0, "cost": 0.01},
    {"client": "opencode", "sessionId": "ses_9", "model": "gemini-3-pro", "input": 5, "output": 5, "cost": None},
    {"client": "codex", "model": "sem-sessao", "input": 1, "output": 1, "cost": 1},
]}


@pytest.fixture(autouse=True)
def _limpo(monkeypatch):
    tokscale.limpar_cache()
    monkeypatch.delenv("JIG_TOKSCALE", raising=False)
    yield
    tokscale.limpar_cache()


def _com_tokscale(monkeypatch):
    monkeypatch.setattr(tokscale.shutil, "which", lambda nome: "/usr/bin/tokscale" if nome == "tokscale" else None)


def _ok(saida, chamadas=None):
    def executar(cmd):
        if chamadas is not None:
            chamadas.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(saida), stderr="")
    return executar


def test_linhas_por_sessao_e_modelo():
    s = tokscale.linhas_por_sessao(RELATORIO)
    assert set(s) == {"abc", "ses_9"}
    opus = s["abc"][0]
    assert (opus["entrada"], opus["cache"], opus["saida"], opus["custo"]) == (100, 1200, 60, 1.25)  # raciocínio na saída
    assert len(s["abc"]) == 2 and s["ses_9"][0]["custo"] is None


def test_por_sessao_sem_tokscale(monkeypatch):
    monkeypatch.setattr(tokscale.shutil, "which", lambda nome: None)
    r = tokscale.por_sessao("2026-11-01", "2026-12-01", executar=lambda cmd: pytest.fail("não deveria rodar"))
    assert r["disponivel"] is False and "npm install -g tokscale" in r["dica"] and r["sessoes"] == {}


def test_por_sessao_roda_offline_no_periodo_e_guarda_cache(monkeypatch):
    _com_tokscale(monkeypatch)
    chamadas = []
    r = tokscale.por_sessao("2026-11-01", "2026-12-01", executar=_ok(RELATORIO, chamadas))
    assert r["disponivel"] and not r["erro"] and set(r["sessoes"]) == {"abc", "ses_9"}
    assert chamadas[0] == ["/usr/bin/tokscale", "models", "--json", "--group-by", "client,session,model",
                           "--since", "2026-11-01", "--until", "2026-12-01", "--no-spinner"]
    tokscale.por_sessao("2026-11-01", "2026-12-01", executar=_ok(RELATORIO, chamadas))
    assert len(chamadas) == 1  # veio do cache
    tokscale.por_sessao("2026-10-01", "2026-12-01", executar=_ok(RELATORIO, chamadas))
    assert len(chamadas) == 2  # outro período, outra leitura


def test_custo_zero_com_tokens_e_modelo_sem_preco():
    s = tokscale.linhas_por_sessao({"entries": [
        {"sessionId": "a", "model": "novo", "input": 10, "output": 5, "cost": 0.0},
        {"sessionId": "b", "model": "vazio", "input": 0, "output": 0, "cost": 0.0}]})
    assert s["a"][0]["custo"] is None and s["b"][0]["custo"] == 0.0


def test_sem_rede_cai_para_offline(monkeypatch):
    _com_tokscale(monkeypatch)
    chamadas = []

    def executar(cmd):
        chamadas.append(cmd)
        if "--offline" not in cmd:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="error: network")
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(RELATORIO), stderr="")
    r = tokscale.por_sessao("2026-11-01", "2026-12-01", executar=executar)
    assert not r["erro"] and set(r["sessoes"]) == {"abc", "ses_9"} and chamadas[-1][-1] == "--offline"


def test_por_sessao_mostra_erros_sem_levantar(monkeypatch):
    _com_tokscale(monkeypatch)
    falha = lambda cmd: subprocess.CompletedProcess(cmd, 2, stdout="", stderr="algo\nerror: deu ruim")  # noqa: E731
    assert tokscale.por_sessao("2026-11-01", executar=falha)["erro"] == "tokscale: error: deu ruim"
    tokscale.limpar_cache()
    lixo = lambda cmd: subprocess.CompletedProcess(cmd, 0, stdout="não é json", stderr="")  # noqa: E731
    assert "JSON" in tokscale.por_sessao("2026-11-01", executar=lixo)["erro"]

    def demora(cmd):
        raise subprocess.TimeoutExpired(cmd, 1)
    assert "passou de" in tokscale.por_sessao("2026-11-01", executar=demora)["erro"]


def test_jig_tokscale_aponta_outro_executavel(monkeypatch):
    monkeypatch.setenv("JIG_TOKSCALE", "meu-tokscale")
    monkeypatch.setattr(tokscale.shutil, "which", lambda nome: "C:\\bin\\meu-tokscale.cmd" if nome == "meu-tokscale" else None)
    assert tokscale.comando() == ["cmd", "/c", "C:\\bin\\meu-tokscale.cmd"]


def test_doctor_tokscale_opcional(monkeypatch):
    monkeypatch.setattr(tokscale.shutil, "which", lambda nome: None)
    assert doctor.checar_tokscale().estado == doctor.AVISO
    _com_tokscale(monkeypatch)
    c = doctor.checar_tokscale(lambda cmd: subprocess.CompletedProcess(cmd, 0, stdout="tokscale 4.23.1\n", stderr=""))
    assert c.estado == doctor.OK and c.detalhe == "tokscale 4.23.1"
