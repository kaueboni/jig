import base64

import anyio
from typer.testing import CliRunner

from firma import executor, notificacao
from firma.cli import app

from test_executor import Roteiro, _sem_fallback, projeto  # noqa: F401  (fixture)


# ---------------------------------------------------------------- módulo


def test_ligada_respeita_config_e_ambiente(monkeypatch):
    assert notificacao.ligada({}, "pr")
    assert not notificacao.ligada({"notificacao": {"desktop": False}}, "pr")
    assert not notificacao.ligada({"notificacao": {"eventos": ["fim"]}}, "pr")
    assert notificacao.ligada({"notificacao": {"eventos": ["fim"]}}, "fim")
    monkeypatch.setenv("FIRMA_NOTIFICAR", "0")
    assert not notificacao.ligada({}, "pr")


def test_avisar_encurta_e_nunca_levanta(avisos, monkeypatch):
    assert notificacao.avisar("PRD-1 estacionado", "linha\ncom   espaços " + "x" * 400, evento="estacionado")
    titulo, texto, _, _ = avisos[-1]
    assert texto.startswith("linha com espaços") and len(texto) == 240 and texto.endswith("…")

    def quebra(*a):
        raise OSError("sem powershell")

    monkeypatch.setattr(notificacao, "_envio", quebra)
    assert notificacao.avisar("t", "x") is False  # falha engolida, turno segue


def test_comando_windows_usa_aumid_do_powershell_e_escapa():
    cmd = notificacao.comando_windows("PRD-7 pronto", "Calculadora <soma> & 'resto'", "https://github.com/a/b/pull/1?x=1&y=2")
    assert cmd[:4] == ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand"]
    script = base64.b64decode(cmd[4]).decode("utf-16-le")
    assert notificacao.AUMID_POWERSHELL in script
    assert "&lt;soma&gt; &amp; ''resto''" in script  # XML escapado e aspas simples dobradas para o PowerShell
    assert 'launch="https://github.com/a/b/pull/1?x=1&amp;y=2"' in script
    assert "Firma · PRD-7 pronto" in script


def test_comando_linux_e_mac(monkeypatch):
    monkeypatch.setattr(notificacao.shutil, "which", lambda nome: None)
    assert notificacao.comando_linux("t", "x", True) is None
    assert notificacao.comando_mac("t", 'diz "oi"', None)[0] == "osascript"
    monkeypatch.setattr(notificacao.shutil, "which", lambda nome: "/usr/bin/" + nome)
    assert "critical" in notificacao.comando_linux("t", "x", True)
    assert notificacao.comando_mac("t", "x", "https://pr")[-2:] == ["-open", "https://pr"]


def test_cli_notificar(avisos):
    r = CliRunner().invoke(app, ["notificar", "oi"])
    assert r.exit_code == 0, r.output
    assert avisos == [("teste", "oi", None, False)]


# ---------------------------------------------------------------- no turno


def _rodar(roteiro):
    return anyio.run(lambda: executor.rodar_turno(roteiro, lambda t, **d: None, sem_pr=True))


def test_turno_sem_github_avisa_pronto_e_fim(projeto, avisos):
    _rodar(Roteiro())
    titulos = [a[0] for a in avisos]
    assert titulos == ["PRD-001 pronto na branch", "Fim do turno"]
    assert avisos[0][2].startswith("file:") and avisos[0][2].endswith("INBOX.md")
    assert "0 PR(s) · 1 estacionado(s)" in avisos[1][1]


def test_estacionado_avisa_urgente(projeto, avisos):
    _rodar(Roteiro(auditor=["VEREDITO: REPROVADO"], advisor_diag="BLOQUEIO: precisa de dependência nova"))
    titulo, texto, abrir, urgente = avisos[0]
    assert titulo == "PRD-001 estacionado" and urgente
    assert texto.startswith("T2: BLOQUEIO") or texto.startswith("T1: BLOQUEIO")


def test_quota_avisa_e_config_filtra(projeto, avisos):
    _sem_fallback(projeto)
    cfg = projeto / ".firma" / "config.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8") + '\n[notificacao]\neventos = ["quota"]\n', encoding="utf-8")

    class Cara(Roteiro):
        async def __call__(self, pedido, quota):
            r = await super().__call__(pedido, quota)
            if pedido.papel == "developer":
                quota.semanal = 0.65
            return r

    _rodar(Cara())
    assert [a[0] for a in avisos] == ["Claude fora do turno"]  # "fim" desligado pelo config


def test_desligado_no_config_nao_avisa(projeto, avisos):
    cfg = projeto / ".firma" / "config.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8") + "\n[notificacao]\ndesktop = false\n", encoding="utf-8")
    _rodar(Roteiro())
    assert avisos == []
