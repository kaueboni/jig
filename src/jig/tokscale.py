"""Tokscale (github.com/junhoyeo/tokscale): tokens e custo estimado de cada sessão do Jig.

O Jig sabe de qual PRD é cada sessão (as do /prd, pelo ID da sessão do Claude Code anotado no
PRD; as de execução, pelo ID que o harness devolve). O tokscale lê os logs locais do Claude Code e
do OpenCode e sabe quanto cada sessão gastou, com a tabela de preços dele (LiteLLM). O painel
junta os dois pelo ID. É opcional: sem o `tokscale` no PATH, a página Tokens mostra só os tokens
que o próprio Jig registrou, sem custo.

O tokscale roda sem `--offline` para buscar a tabela pública de preços (LiteLLM/OpenRouter): no modo
offline, os modelos que ainda não estão no cache dele saem com custo 0. Os seus dados de uso não
saem da máquina (o tokscale só envia algo com `tokscale submit`). Sem rede, cai para `--offline`.
O resultado fica guardado por um minuto, porque o painel consulta a cada poucos segundos.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from datetime import date

TEMPO_LIMITE = 90  # segundos: a primeira leitura de um histórico grande pode demorar
VALIDADE_CACHE = 60
DICA_INSTALAR = "Instale o tokscale (`npm install -g tokscale`) para ver o custo estimado de cada sessão."

_cache: dict[tuple[str, str], tuple[float, dict]] = {}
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


def _custo(e: dict) -> float | None:
    """Custo 0 com tokens = modelo sem preço na tabela: vira None (o painel mostra "—", não US$ 0,00)."""
    if e.get("cost") is None:
        return None
    custo = float(e["cost"])
    tokens = sum(int(e.get(k) or 0) for k in ("input", "output", "cacheRead", "cacheWrite", "reasoning"))
    return None if custo == 0 and tokens > 0 else custo


def linhas_por_sessao(relatorio: dict) -> dict[str, list[dict]]:
    """Do JSON de `tokscale models --group-by client,session,model` para {id da sessão: [por modelo]}.
    Cache = leitura + escrita de cache; o raciocínio entra na saída (é cobrado como saída)."""
    saida: dict[str, list[dict]] = {}
    for e in relatorio.get("entries") or []:
        sid = str(e.get("sessionId") or "")
        if not sid:
            continue
        saida.setdefault(sid, []).append({
            "cliente": e.get("client") or "",
            "modelo": e.get("model") or "?",
            "entrada": int(e.get("input") or 0),
            "cache": int(e.get("cacheRead") or 0) + int(e.get("cacheWrite") or 0),
            "saida": int(e.get("output") or 0) + int(e.get("reasoning") or 0),
            "custo": _custo(e),
        })
    return saida


def por_sessao(desde: str, ate: str | None = None, executar=_executar) -> dict:
    """`{"disponivel", "erro", "dica", "sessoes": {id: [linhas]}}` do período. Nunca levanta."""
    ate = ate or date.today().isoformat()
    base = {"disponivel": False, "erro": "", "dica": "", "sessoes": {}}
    cmd = comando()
    if cmd is None:
        return {**base, "dica": DICA_INSTALAR}
    with _trava:  # um tokscale por vez, mesmo com várias abas abertas
        guardado = _cache.get((desde, ate))
        if guardado and time.monotonic() - guardado[0] < VALIDADE_CACHE:
            return guardado[1]
        args = cmd + ["models", "--json", "--group-by", "client,session,model", "--since", desde, "--until", ate, "--no-spinner"]
        try:
            r = executar(args)
            if r.returncode != 0:  # sem rede para a tabela de preços: tenta com o cache local
                r = executar(args + ["--offline"])
        except subprocess.TimeoutExpired:
            return {**base, "disponivel": True, "erro": f"o tokscale passou de {TEMPO_LIMITE}s; o custo volta na próxima leitura"}
        except (OSError, subprocess.SubprocessError) as e:
            return {**base, "erro": f"não consegui rodar o tokscale: {e}"}
        if r.returncode != 0:
            msg = (r.stderr or r.stdout or "").strip().splitlines()
            return {**base, "disponivel": True, "erro": "tokscale: " + (msg[-1] if msg else f"saiu com código {r.returncode}")}
        try:
            relatorio = json.loads(r.stdout)
        except json.JSONDecodeError:
            return {**base, "disponivel": True, "erro": "o tokscale não devolveu JSON (versão antiga? rode `npm install -g tokscale`)"}
        res = {**base, "disponivel": True, "sessoes": linhas_por_sessao(relatorio)}
        _cache[(desde, ate)] = (time.monotonic(), res)
        return res


def limpar_cache() -> None:
    with _trava:
        _cache.clear()
