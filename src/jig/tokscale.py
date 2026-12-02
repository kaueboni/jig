"""Tokscale (github.com/junhoyeo/tokscale): o uso de tokens de toda a máquina, não só o do Jig.

O Jig só conta as sessões que ele mesmo abriu. O tokscale lê os logs locais de dezenas de agentes
(Claude Code, OpenCode, Codex, Gemini CLI, Cursor…) e mostra o resto: o que você usou à mão, em
outros projetos e em outras ferramentas. É opcional: sem o `tokscale` no PATH, o painel só avisa.

Regras do painel valem aqui também: a unidade é cliente · modelo (nunca somando modelos diferentes)
e não há custo em dinheiro, só tokens. Rodamos sempre com `--offline` (nada sai da máquina) e
guardamos o resultado por um minuto, porque o painel consulta a cada poucos segundos.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from datetime import date, timedelta

TEMPO_LIMITE = 90  # segundos: a primeira leitura de um histórico grande pode demorar
VALIDADE_CACHE = 60
DICA_INSTALAR = "Instale com `npm install -g tokscale` (ou `bun add -g tokscale`) e reabra o painel."

# cliente do tokscale → harness do Jig (para usar a mesma cor); os outros ficam neutros
HARNESS_DO_CLIENTE = {"claude": "claude-code", "opencode": "opencode"}
NOMES_CLIENTE = {"claude": "Claude Code", "opencode": "OpenCode", "codex": "Codex CLI", "gemini": "Gemini CLI",
                 "cursor": "Cursor", "copilot": "GitHub Copilot", "amp": "Amp", "cline": "Cline", "kiro": "Kiro",
                 "goose": "Goose", "qwen": "Qwen CLI", "roocode": "Roo Code", "kilocode": "Kilo Code", "zed": "Zed",
                 "droid": "Droid", "crush": "Crush", "warp": "Warp", "trae": "Trae", "antigravity": "Antigravity"}

_cache: dict[int, tuple[float, dict]] = {}
_trava = threading.Lock()


def comando() -> list[str] | None:
    """O executável: `JIG_TOKSCALE` (caminho ou comando) ou `tokscale` no PATH. Sem npx: baixar
    pacote a cada leitura do painel seria lento e imprevisível."""
    nome = os.environ.get("JIG_TOKSCALE") or "tokscale"
    caminho = shutil.which(nome)
    if not caminho:
        return None
    if caminho.lower().endswith((".cmd", ".bat")):
        return ["cmd", "/c", caminho]
    return [caminho]


def _executar(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=TEMPO_LIMITE, stdin=subprocess.DEVNULL)


def nome_cliente(cliente: str) -> str:
    return NOMES_CLIENTE.get(cliente, cliente or "?")


def resumir(grafico: dict, datas: list[str]) -> list[dict]:
    """Do JSON de `tokscale graph` para linhas cliente · modelo, com série diária alinhada a `datas`.
    Cache = leitura + escrita de cache; o raciocínio entra na saída (é cobrado como saída)."""
    linhas: dict[tuple[str, str], dict] = {}
    for dia in grafico.get("contributions") or []:
        d = str(dia.get("date", ""))
        if d not in datas:
            continue
        for c in dia.get("clients") or []:
            cli, mod = c.get("client") or "?", c.get("modelId") or "?"
            t = c.get("tokens") or {}
            entrada = int(t.get("input") or 0)
            cache = int(t.get("cacheRead") or 0) + int(t.get("cacheWrite") or 0)
            saida = int(t.get("output") or 0) + int(t.get("reasoning") or 0)
            total = entrada + cache + saida
            if not total:
                continue
            ln = linhas.setdefault((cli, mod), {
                "cliente": cli, "nome_cliente": nome_cliente(cli), "harness": HARNESS_DO_CLIENTE.get(cli, ""),
                "modelo": mod, "provedor": c.get("providerId") or "", "entrada": 0, "cache": 0, "saida": 0,
                "total": 0, "mensagens": 0, "serie": [0] * len(datas)})
            ln["entrada"] += entrada
            ln["cache"] += cache
            ln["saida"] += saida
            ln["total"] += total
            ln["mensagens"] += int(c.get("messages") or 0)
            ln["serie"][datas.index(d)] += total
    return sorted(linhas.values(), key=lambda x: (x["nome_cliente"].lower(), -x["total"]))


def uso(dias: int = 7, executar=_executar, hoje: date | None = None) -> dict:
    """`{"disponivel", "dias", "linhas", "erro", "dica", "versao"}`. Nunca levanta: o painel mostra o erro."""
    dias = max(1, min(int(dias), 60))
    hoje = hoje or date.today()
    datas = [(hoje - timedelta(days=d)).isoformat() for d in range(dias - 1, -1, -1)]
    base = {"disponivel": False, "dias": datas, "linhas": [], "erro": "", "dica": "", "versao": ""}
    cmd = comando()
    if cmd is None:
        return {**base, "dica": DICA_INSTALAR}
    with _trava:  # um tokscale por vez, mesmo com várias abas abertas
        guardado = _cache.get(dias)
        if guardado and time.monotonic() - guardado[0] < VALIDADE_CACHE and guardado[1]["dias"] == datas:
            return guardado[1]
        try:
            r = executar(cmd + ["graph", "--since", datas[0], "--until", datas[-1], "--offline", "--no-spinner"])
        except subprocess.TimeoutExpired:
            return {**base, "disponivel": True, "erro": f"o tokscale passou de {TEMPO_LIMITE}s; tente de novo daqui a pouco"}
        except (OSError, subprocess.SubprocessError) as e:
            return {**base, "erro": f"não consegui rodar o tokscale: {e}"}
        if r.returncode != 0:
            msg = (r.stderr or r.stdout or "").strip().splitlines()
            return {**base, "disponivel": True, "erro": msg[-1] if msg else f"tokscale saiu com código {r.returncode}"}
        try:
            grafico = json.loads(r.stdout)
        except json.JSONDecodeError:
            return {**base, "disponivel": True, "erro": "o tokscale não devolveu JSON (versão antiga? rode `npm install -g tokscale`)"}
        res = {**base, "disponivel": True, "linhas": resumir(grafico, datas),
               "versao": str((grafico.get("meta") or {}).get("version") or "")}
        _cache[dias] = (time.monotonic(), res)
        return res


def limpar_cache() -> None:
    with _trava:
        _cache.clear()
