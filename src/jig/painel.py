"""`jig painel`: o servidor local do painel (só stdlib).

Só escuta em 127.0.0.1. Segurança local (obrigatória):
- recusa `Host` diferente de `localhost:<porta>` ou `127.0.0.1:<porta>` (protege de DNS rebinding);
- um token aleatório gerado na subida vai na página e é exigido em `X-Jig-Token` em todo `POST` e
  em todo `GET /api/*` (outra aba ou site não consegue ler nem agir);
- sem CORS; `cache-control: no-store` em tudo.

Leitura: `GET /api/retrato`, `/api/eventos?desde=&arquivo=` (ou `?sessao=`), `/api/tokens?dias=7`,
`/api/tokscale?dias=7` (uso de toda a máquina, se o tokscale estiver instalado), `/api/agentes?projeto=`, `/api/regras`, `/api/memoria?projeto=`.
Ações: `POST /api/rodar`, `/api/parar`, `/api/responder`, `/api/fila`, `/api/ordem`, `/api/visto`,
`/api/regra`, `/api/trocar`. O turno roda num processo à parte, que sobrevive ao painel.
"""

from __future__ import annotations

import hmac
import json
import os
import secrets
import subprocess
import sys
import threading
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from jig import retrato
from jig.registro import home_jig

LIMITE_CORPO = 256 * 1024
ARQUIVOS = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8")}


class ErroPedido(Exception):
    def __init__(self, mensagem: str, status: int = HTTPStatus.BAD_REQUEST):
        super().__init__(mensagem)
        self.status = status


# ---------------------------------------------------------------- ações


def _local(prd_key: str):
    from jig import hitl

    if not prd_key or "/" not in prd_key:
        raise ErroPedido("informe o PRD como projeto/PRD-xxx")
    try:
        return hitl.localizar(prd_key)
    except hitl.RespostaInvalida as e:
        raise ErroPedido(str(e), HTTPStatus.NOT_FOUND)


def lancar_turno(projeto: str | None = None) -> dict:
    """Sobe `jig run` num processo à parte, desligado do painel (continua se o painel fechar)."""
    from jig.trava import trava_ativa

    if trava_ativa() is not None:
        raise ErroPedido("já existe um turno rodando", HTTPStatus.CONFLICT)
    cmd = [sys.executable, "-m", "jig", "run"] + (["-p", projeto] if projeto else [])
    pasta = home_jig() / "logs"
    pasta.mkdir(parents=True, exist_ok=True)
    saida = (pasta / f"run-{datetime.now():%Y%m%d-%H%M%S}.out").open("ab")
    kw: dict = {"stdin": subprocess.DEVNULL, "stdout": saida, "stderr": subprocess.STDOUT, "close_fds": True,
                "env": {**os.environ, "PYTHONIOENCODING": "utf-8"}}
    if os.name == "nt":
        kw["creationflags"] = (getattr(subprocess, "DETACHED_PROCESS", 0x8) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
                               | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
    else:
        kw["start_new_session"] = True
    proc = subprocess.Popen(cmd, **kw)
    saida.close()
    return {"pid": proc.pid}


def _propor_em_segundo_plano(local, resposta: dict) -> None:
    def tarefa() -> None:
        from jig.cli import propor_regra

        try:
            propor_regra(local, resposta)
        except Exception:  # a resposta já foi gravada; a proposta é um extra
            pass

    threading.Thread(target=tarefa, daemon=True, name="jig-proposta").start()


def acao(caminho: str, corpo: dict) -> dict:
    from jig import executor, hitl, prd as prdmod, regras, troca
    from jig.eventos import Registro

    registro = Registro(mostrar=None)
    if caminho == "/api/rodar":
        return lancar_turno(corpo.get("projeto") or None)
    if caminho == "/api/parar":
        if executor.trava_ativa() is None:
            raise ErroPedido("nenhum turno rodando", HTTPStatus.CONFLICT)
        executor.pedir_parada()
        return {"ok": True}
    if caminho == "/api/responder":
        local = _local(corpo.get("prd", ""))
        try:
            r = hitl.responder(local, corpo.get("acao") or None, corpo.get("texto") or "", registro=registro)
        except hitl.RespostaInvalida as e:
            raise ErroPedido(str(e))
        if r.get("texto") and corpo.get("propor_regra", True):
            _propor_em_segundo_plano(local, r)
        return {"ok": True, "resposta": r}
    if caminho == "/api/fila":
        local = _local(corpo.get("prd", ""))
        p = prdmod.ler(local.caminho)
        backlog = local.raiz / ".jig" / "backlog"
        r = prdmod.checar(p, {x.id for x in prdmod.listar(backlog)})
        if not r.pronto:
            raise ErroPedido("o PRD não passa na regra de pronto: " + "; ".join(r.erros))
        if p.status not in ("rascunho", "pronto"):
            raise ErroPedido(f"{p.id} está em {p.status}; não volta para a fila por aqui")
        prdmod.mudar_status(local.caminho, "pronto")
        registro(f"{p.id} posto na fila pelo painel", prd=p.id, papel="você", projeto=local.projeto, tipo="resposta", acao="fila", alvo=p.id)
        return {"ok": True}
    if caminho == "/api/ordem":
        if corpo.get("prd"):
            local = _local(corpo["prd"])
            ids = [prdmod.ler(c).id for c in executor.fila(local.raiz)]
            if local.prd_id not in ids:
                raise ErroPedido(f"{local.prd_id} não está na fila")
            i = ids.index(local.prd_id)
            j = i - 1 if corpo.get("direcao") == "cima" else i + 1
            if 0 <= j < len(ids):
                ids[i], ids[j] = ids[j], ids[i]
            executor.reordenar(local.raiz, ids)
            return {"ok": True, "ordem": ids}
        raiz = _raiz_do_projeto(corpo.get("projeto", ""))
        executor.reordenar(raiz, [str(x) for x in corpo.get("ids") or []])
        return {"ok": True}
    if caminho == "/api/visto":
        ids = corpo.get("ids") or ([corpo["id"]] if corpo.get("id") else [])
        retrato.marcar_visto([str(i) for i in ids])
        return {"ok": True}
    if caminho == "/api/regra":
        raiz = _raiz_do_projeto(corpo.get("projeto", ""))
        rid = str(corpo.get("id", "")).upper()
        try:
            if corpo.get("acao") == "aprovar":
                papeis = corpo.get("papeis")
                r = regras.aprovar(raiz, rid, corpo.get("texto") or None, corpo.get("escopo") or None,
                                   [str(p) for p in papeis] if isinstance(papeis, list) else None)
                return {"ok": True, "regra": r.como_dict()}
            if corpo.get("acao") == "descartar":
                regras.descartar(raiz, rid)
                return {"ok": True}
        except KeyError as e:
            raise ErroPedido(e.args[0], HTTPStatus.NOT_FOUND)
        raise ErroPedido("acao deve ser aprovar ou descartar")
    if caminho == "/api/trocar":
        local = _local(corpo.get("prd", ""))
        try:
            return {"ok": True, **troca.pedir(local, corpo.get("papel") or "developer", corpo.get("para") or "", registro=registro)}
        except troca.TrocaInvalida as e:
            raise ErroPedido(str(e))
    raise ErroPedido("rota desconhecida", HTTPStatus.NOT_FOUND)


def _raiz_do_projeto(nome: str) -> Path:
    from jig.registro import listar

    achado = next((p for p in listar() if p["nome"] == nome), None)
    if achado is None:
        raise ErroPedido(f"projeto não registrado: {nome}", HTTPStatus.NOT_FOUND)
    return Path(achado["caminho"])


def leitura(caminho: str, q: dict) -> dict:
    from jig import eventos

    um = lambda k, padrao=None: (q.get(k) or [padrao])[0]  # noqa: E731
    if caminho == "/api/retrato":
        return retrato.retrato()
    if caminho == "/api/eventos":
        if um("sessao"):
            return {"sessao": um("sessao"), "eventos": retrato.logs_da_sessao(um("sessao"))}
        try:
            desde = int(um("desde", "0") or 0)
        except ValueError:
            desde = 0
        nome, pos, evs = eventos.ler_desde(um("arquivo"), desde)
        return {"arquivo": nome, "desde": pos, "eventos": evs, "hoje": eventos.arquivo_do_dia().name}
    if caminho == "/api/tokens":
        try:
            dias = max(1, min(int(um("dias", "7") or 7), 60))
        except ValueError:
            dias = 7
        return retrato.tokens(dias)
    if caminho == "/api/tokscale":
        from jig import tokscale

        try:
            dias = max(1, min(int(um("dias", "7") or 7), 60))
        except ValueError:
            dias = 7
        if um("forcar"):
            tokscale.limpar_cache()
        return tokscale.uso(dias)
    try:
        if caminho == "/api/agentes":
            return retrato.agentes(um("projeto"))
        if caminho == "/api/memoria":
            return retrato.lista_memoria(um("projeto"))
    except KeyError as e:
        raise ErroPedido(e.args[0], HTTPStatus.NOT_FOUND)
    if caminho == "/api/regras":
        return retrato.lista_regras()
    raise ErroPedido("rota desconhecida", HTTPStatus.NOT_FOUND)


# ---------------------------------------------------------------- servidor


def pagina(token: str) -> bytes:
    html = resources.files("jig.web").joinpath("index.html").read_text(encoding="utf-8")
    return html.replace("__JIG_TOKEN__", token).encode("utf-8")


class Painel(BaseHTTPRequestHandler):
    server_version = "jig"
    sys_version = ""
    token = ""  # definido em servidor()

    def log_message(self, formato, *args):  # silencioso: o terminal mostra só o endereço
        pass

    def _host_ok(self) -> bool:
        porta = self.server.server_address[1]
        return self.headers.get("Host", "") in (f"localhost:{porta}", f"127.0.0.1:{porta}")

    def _token_ok(self) -> bool:
        return hmac.compare_digest(self.headers.get("X-Jig-Token", ""), self.token)

    def _origem_ok(self) -> bool:
        origem = self.headers.get("Origin")
        if not origem:
            return True
        porta = self.server.server_address[1]
        return origem in (f"http://localhost:{porta}", f"http://127.0.0.1:{porta}")

    def _enviar(self, status: int, corpo: bytes, tipo: str = "application/json; charset=utf-8") -> None:
        self.send_response(status)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        if tipo.startswith("text/html"):
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                             "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(corpo)

    def _json(self, status: int, dados: dict) -> None:
        self._enviar(status, json.dumps(dados, ensure_ascii=False, default=str).encode("utf-8"))

    def _recusar(self) -> None:
        self._json(HTTPStatus.FORBIDDEN, {"erro": "recusado"})

    def do_GET(self) -> None:  # noqa: N802
        if not self._host_ok():
            return self._recusar()
        url = urlparse(self.path)
        if url.path == "/favicon.ico":
            self.send_response(HTTPStatus.NO_CONTENT)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        if url.path in ARQUIVOS:
            nome, tipo = ARQUIVOS[url.path]
            if nome == "index.html":
                return self._enviar(HTTPStatus.OK, pagina(self.token), tipo)
            return self._enviar(HTTPStatus.OK, resources.files("jig.web").joinpath(nome).read_bytes(), tipo)
        if not url.path.startswith("/api/"):
            return self._json(HTTPStatus.NOT_FOUND, {"erro": "não encontrado"})
        if not self._token_ok():
            return self._recusar()
        try:
            self._json(HTTPStatus.OK, leitura(url.path, parse_qs(url.query)))
        except ErroPedido as e:
            self._json(e.status, {"erro": str(e)})
        except Exception as e:  # o painel não cai por um erro de leitura
            self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"erro": f"{type(e).__name__}: {e}"})

    def do_POST(self) -> None:  # noqa: N802
        if not (self._host_ok() and self._token_ok() and self._origem_ok()):
            return self._recusar()
        try:
            tamanho = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            tamanho = -1
        if tamanho < 0 or tamanho > LIMITE_CORPO:
            return self._json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"erro": "corpo grande demais"})
        try:
            corpo = json.loads(self.rfile.read(tamanho) or b"{}") if tamanho else {}
            if not isinstance(corpo, dict):
                raise ValueError
        except ValueError:
            return self._json(HTTPStatus.BAD_REQUEST, {"erro": "JSON inválido"})
        try:
            self._json(HTTPStatus.OK, acao(urlparse(self.path).path, corpo))
        except ErroPedido as e:
            self._json(e.status, {"erro": str(e)})
        except Exception as e:
            self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"erro": f"{type(e).__name__}: {e}"})

    def do_PUT(self) -> None:  # noqa: N802
        self._recusar()

    do_DELETE = do_PATCH = do_OPTIONS = do_PUT


def servidor(porta: int = 8765, token: str | None = None) -> ThreadingHTTPServer:
    """Cria o servidor em 127.0.0.1 (porta 0 = qualquer livre). O token fica em `srv.token`."""
    token = token or secrets.token_urlsafe(32)
    manipulador = type("PainelJig", (Painel,), {"token": token})
    srv = ThreadingHTTPServer(("127.0.0.1", porta), manipulador)
    srv.daemon_threads = True
    srv.token = token  # type: ignore[attr-defined]
    return srv


def servir(porta: int = 8765, abrir: bool = True, mostrar=print) -> None:
    ultimo_erro = None
    for tentativa in range(10):
        try:
            srv = servidor(porta + tentativa)
            break
        except OSError as e:
            ultimo_erro = e
    else:
        raise OSError(f"nenhuma porta livre a partir de {porta}: {ultimo_erro}")
    endereco = f"http://127.0.0.1:{srv.server_address[1]}/"
    mostrar(f"Painel do Jig em {endereco}  (Ctrl+C para fechar; o turno continua rodando)")
    if abrir:
        import webbrowser

        threading.Timer(0.4, lambda: webbrowser.open(endereco)).start()
    try:
        srv.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
