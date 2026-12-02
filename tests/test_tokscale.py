"""Tokscale: o uso de toda a máquina na página Tokens (opcional, só tokens, sem custo)."""

import json
import subprocess
from datetime import date

import pytest

from jig import doctor, tokscale

HOJE = date(2026, 12, 1)


def _grafico():
    def cli(client, model, inp, out, cr=0, cw=0, rs=0, msgs=1):
        return {"client": client, "modelId": model, "providerId": "anthropic", "messages": msgs, "cost": 9.99,
                "tokens": {"input": inp, "output": out, "cacheRead": cr, "cacheWrite": cw, "reasoning": rs}}
    return {"meta": {"version": "4.23.1"}, "contributions": [
        {"date": "2026-11-30", "clients": [cli("claude", "claude-sonnet-4-5", 100, 50, 1000, 200, msgs=2), cli("codex", "gpt-5", 10, 5, rs=5)]},
        {"date": "2026-12-01", "clients": [cli("claude", "claude-sonnet-4-5", 1, 1), cli("claude", "claude-opus-4-5", 7, 3)]},
        {"date": "2026-11-01", "clients": [cli("claude", "claude-sonnet-4-5", 999999, 0)]},  # fora da janela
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


def test_resumir_por_cliente_e_modelo_sem_somar_modelos():
    datas = ["2026-11-30", "2026-12-01"]
    linhas = tokscale.resumir(_grafico(), datas)
    chaves = {(l["cliente"], l["modelo"]) for l in linhas}
    assert chaves == {("claude", "claude-sonnet-4-5"), ("claude", "claude-opus-4-5"), ("codex", "gpt-5")}
    sonnet = next(l for l in linhas if l["modelo"] == "claude-sonnet-4-5")
    assert (sonnet["entrada"], sonnet["cache"], sonnet["saida"]) == (101, 1200, 51)
    assert sonnet["total"] == 1352 and sonnet["serie"] == [1350, 2] and sonnet["mensagens"] == 3
    assert sonnet["harness"] == "claude-code" and sonnet["nome_cliente"] == "Claude Code"
    gpt = next(l for l in linhas if l["cliente"] == "codex")
    assert gpt["saida"] == 10 and gpt["harness"] == ""  # raciocínio entra na saída
    assert all("cost" not in l and "custo" not in l for l in linhas)  # só tokens


def test_uso_sem_tokscale_instalado(monkeypatch):
    monkeypatch.setattr(tokscale.shutil, "which", lambda nome: None)
    r = tokscale.uso(7, executar=lambda cmd: pytest.fail("não deveria rodar"), hoje=HOJE)
    assert r["disponivel"] is False and "npm install -g tokscale" in r["dica"] and len(r["dias"]) == 7


def test_uso_roda_offline_na_janela_e_guarda_cache(monkeypatch):
    _com_tokscale(monkeypatch)
    chamadas = []
    r = tokscale.uso(2, executar=_ok(_grafico(), chamadas), hoje=HOJE)
    assert r["disponivel"] and not r["erro"] and r["versao"] == "4.23.1" and len(r["linhas"]) == 3
    assert chamadas[0] == ["/usr/bin/tokscale", "graph", "--since", "2026-11-30", "--until", "2026-12-01", "--offline", "--no-spinner"]
    tokscale.uso(2, executar=_ok(_grafico(), chamadas), hoje=HOJE)
    assert len(chamadas) == 1  # segunda leitura veio do cache
    tokscale.limpar_cache()
    tokscale.uso(2, executar=_ok(_grafico(), chamadas), hoje=HOJE)
    assert len(chamadas) == 2


def test_uso_mostra_erros_sem_levantar(monkeypatch):
    _com_tokscale(monkeypatch)
    falha = lambda cmd: subprocess.CompletedProcess(cmd, 2, stdout="", stderr="algo\nerror: deu ruim")  # noqa: E731
    assert tokscale.uso(7, executar=falha, hoje=HOJE)["erro"] == "error: deu ruim"
    lixo = lambda cmd: subprocess.CompletedProcess(cmd, 0, stdout="não é json", stderr="")  # noqa: E731
    assert "JSON" in tokscale.uso(7, executar=lixo, hoje=HOJE)["erro"]

    def demora(cmd):
        raise subprocess.TimeoutExpired(cmd, 1)
    assert "passou de" in tokscale.uso(7, executar=demora, hoje=HOJE)["erro"]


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
