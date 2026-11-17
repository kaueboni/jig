"""Avisos no desktop nos momentos que pedem a pessoa: PR pronto, PRD estacionado, quota e fim do turno.

Sem dependências: usa o que cada sistema já traz (PowerShell no Windows, terminal-notifier ou
osascript no macOS, notify-send no Linux). Nunca derruba o turno: qualquer falha é engolida.

No Windows, a notificação sai com o identificador do próprio PowerShell, que sempre está registrado
(um identificador próprio, sem registro, faz o Windows descartar o aviso em silêncio). Não precisa de
admin. Clicar no aviso abre o PR ou o INBOX.

Persistentes: os eventos em `[notificacao] persistente` (padrão: pr e estacionado) ficam na tela até
você clicar. No Windows isso é o cenário "lembrete" do toast, com botões Abrir e Dispensar; no Linux,
urgência crítica sem tempo de expirar. No macOS quem decide é o sistema: em Ajustes > Notificações,
mude o estilo do app do terminal (ou do terminal-notifier) para "Alertas".

Desligar: `[notificacao] desktop = false` no `.firma/config.toml`, ou `FIRMA_NOTIFICAR=0` no ambiente.
"""

from __future__ import annotations

import base64
import os
import platform
import shutil
import subprocess
from typing import Callable
from xml.sax.saxutils import escape

EVENTOS = ("pr", "estacionado", "quota", "fim")
PERSISTENTES = ("pr", "estacionado")
AUMID_POWERSHELL = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"

# Troca nos testes para capturar os avisos sem mostrar nada.
Envio = Callable[[str, str, "str | None", bool, bool], None]
_envio: Envio | None = None


def ligada(cfg: dict | None, evento: str) -> bool:
    if os.environ.get("FIRMA_NOTIFICAR", "").strip().lower() in ("0", "false", "nao", "não", "off"):
        return False
    n = (cfg or {}).get("notificacao") or {}
    if not n.get("desktop", True):
        return False
    eventos = n.get("eventos")
    return evento in (eventos if isinstance(eventos, list) else EVENTOS)


def persistente(cfg: dict | None, evento: str) -> bool:
    valor = ((cfg or {}).get("notificacao") or {}).get("persistente", list(PERSISTENTES))
    if isinstance(valor, bool):
        return valor
    return evento in (valor if isinstance(valor, list) else PERSISTENTES)


def avisar(titulo: str, texto: str, abrir: str | None = None, urgente: bool = False,
           cfg: dict | None = None, evento: str = "fim", fixo: bool | None = None) -> bool:
    """Mostra o aviso se o evento estiver ligado. `fixo` força (ou impede) que fique na tela até o clique.

    Devolve True se tentou mostrar."""
    if not ligada(cfg, evento):
        return False
    titulo, texto = _curto(titulo, 80), _curto(texto, 240)
    fica = persistente(cfg, evento) if fixo is None else fixo
    try:
        (_envio or _enviar)(titulo, texto, abrir, urgente, fica)
    except Exception:
        return False
    return True


def _curto(s: str, limite: int) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= limite else s[: limite - 1] + "…"


def _enviar(titulo: str, texto: str, abrir: str | None, urgente: bool, fixo: bool) -> None:
    sistema = platform.system()
    if sistema == "Windows":
        _rodar(comando_windows(titulo, texto, abrir, fixo))
    elif sistema == "Darwin":
        _rodar(comando_mac(titulo, texto, abrir))
    elif sistema == "Linux":
        cmd = comando_linux(titulo, texto, urgente, fixo)
        if cmd:
            _rodar(cmd)


def _rodar(cmd: list[str]) -> None:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # no Windows, sem piscar uma janela de console
    subprocess.run(cmd, timeout=20, capture_output=True, creationflags=flags)


# ---------------------------------------------------------------- comandos por sistema


def xml_toast(titulo: str, texto: str, abrir: str | None, fixo: bool = False) -> str:
    link = escape(abrir, {chr(34): "&quot;"}) if abrir else ""
    atributos = f' activationType="protocol" launch="{link}"' if abrir else ""
    acoes = ""
    if fixo:
        # O cenário "reminder" mantém o toast na tela até um clique, mas só com pelo menos um botão.
        atributos = ' scenario="reminder"' + atributos
        abrir_botao = f'<action content="Abrir" activationType="protocol" arguments="{link}"/>' if abrir else ""
        acoes = f'<actions>{abrir_botao}<action content="Dispensar" activationType="system" arguments="dismiss"/></actions>'
    return (
        f"<toast{atributos}><visual><binding template=\"ToastGeneric\">"
        f"<text>{escape('Firma · ' + titulo)}</text><text>{escape(texto)}</text>"
        f"</binding></visual>{acoes}</toast>"
    )


def script_windows(titulo: str, texto: str, abrir: str | None, fixo: bool = False) -> str:
    xml = xml_toast(titulo, texto, abrir, fixo).replace("'", "''")  # string entre aspas simples no PowerShell
    return (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null\n"
        "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null\n"
        "$x = New-Object Windows.Data.Xml.Dom.XmlDocument\n"
        f"$x.LoadXml('{xml}')\n"
        "$t = [Windows.UI.Notifications.ToastNotification]::new($x)\n"
        f"[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{AUMID_POWERSHELL}').Show($t)\n"
    )


def comando_windows(titulo: str, texto: str, abrir: str | None, fixo: bool = False) -> list[str]:
    # -EncodedCommand (UTF-16LE em base64) evita qualquer problema de aspas e acentos na linha de comando.
    codificado = base64.b64encode(script_windows(titulo, texto, abrir, fixo).encode("utf-16-le")).decode("ascii")
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", codificado]


def comando_mac(titulo: str, texto: str, abrir: str | None) -> list[str]:
    if shutil.which("terminal-notifier"):
        cmd = ["terminal-notifier", "-title", "Firma", "-subtitle", titulo, "-message", texto, "-sound", "default"]
        return cmd + (["-open", abrir] if abrir else [])
    aspas = lambda s: '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'  # noqa: E731
    return ["osascript", "-e", f'display notification {aspas(texto)} with title "Firma" subtitle {aspas(titulo)}']


def comando_linux(titulo: str, texto: str, urgente: bool, fixo: bool = False) -> list[str] | None:
    if not shutil.which("notify-send"):
        return None
    cmd = ["notify-send", "-a", "Firma", "-u", "critical" if urgente or fixo else "normal"]
    return cmd + (["-t", "0"] if fixo else []) + [f"Firma · {titulo}", texto]
