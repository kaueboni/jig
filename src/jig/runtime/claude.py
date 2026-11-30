"""Uma sessão de agente no Claude, pelo Claude Agent SDK e pela assinatura (nunca chave de API)."""

from __future__ import annotations

import time
from typing import Callable

import anyio

from jig.runtime import erros
from jig.runtime.base import Feed, Pedido, Quota, Resposta, caminho_curto
from jig.trava import renovar_trava


def _alvo(nome: str, entrada: dict, cwd) -> str:
    """O arquivo ou comando em que a ferramenta age."""
    if nome == "Bash":
        return str(entrada.get("command", ""))[:120]
    for campo in ("file_path", "path", "notebook_path"):
        if entrada.get(campo):
            return caminho_curto(entrada[campo], cwd)
    for campo in ("pattern", "url", "query", "skill"):
        if entrada.get(campo):
            return str(entrada[campo])
    return ""


def _resumo_ferramenta(nome: str, entrada: dict, cwd) -> str:
    alvo = _alvo(nome, entrada, cwd)
    if nome == "Bash":
        return f"Bash: {alvo}"
    return f"{nome} {alvo}" if alvo else nome


def tokens_do_uso(uso: dict | None) -> tuple[int, int | None, int | None, int | None]:
    """(total, entrada, cache, saída) a partir do `usage` do Agent SDK."""
    if not uso:
        return 0, None, None, None
    entrada = int(uso.get("input_tokens") or 0)
    saida = int(uso.get("output_tokens") or 0)
    cache = int(uso.get("cache_read_input_tokens") or 0) + int(uso.get("cache_creation_input_tokens") or 0)
    return entrada + saida + cache, entrada, cache, saida


def _total_tokens(uso: dict | None) -> int:
    return tokens_do_uso(uso)[0]


async def _uma_vez(pedido: Pedido, registro: Callable, quota: Quota, detalhe: bool, feed: Feed) -> tuple[Resposta, int | None]:
    from claude_agent_sdk import (
        AssistantMessage,
        ClaudeAgentOptions,
        HookMatcher,
        RateLimitEvent,
        ResultMessage,
        SystemMessage,
        TextBlock,
        ToolUseBlock,
        query,
    )

    from jig.guarda import hook

    resposta = Resposta(provider="anthropic", modelo=pedido.modelo or "")
    status_http: int | None = None

    def ao_bloquear(ferramenta: str, motivo: str) -> None:
        resposta.bloqueios.append(motivo)
        feed.ferramenta(f"{ferramenta} recusado: {motivo}", ferramenta, "", ok=False)

    opcoes = ClaudeAgentOptions(
        cwd=str(pedido.cwd),
        resume=pedido.resume,
        permission_mode=pedido.permissao,
        setting_sources=["project"],
        system_prompt={"type": "preset", "preset": "claude_code"},
        hooks={
            "PreToolUse": [
                HookMatcher(
                    matcher=None,
                    hooks=[hook(pedido.cwd, pedido.pode_escrever, pedido.escrita_so_em, ao_bloquear, pedido.escrita_proibida, pedido.skills)],
                    on_failure="block",
                )
            ]
        },
    )
    if pedido.ferramentas is not None:
        opcoes.tools = [f for f in pedido.ferramentas if f != "Skill" or pedido.skills != []]
    if pedido.skills == []:  # nenhuma skill para o papel: a ferramenta nem aparece
        opcoes.disallowed_tools = ["Skill"]
    if pedido.modelo:
        opcoes.model = pedido.modelo
    if pedido.max_turnos:
        opcoes.max_turns = pedido.max_turnos

    textos: list[str] = []
    async for msg in query(prompt=pedido.prompt, options=opcoes):
        renovar_trava()
        if isinstance(msg, SystemMessage) and msg.subtype == "init":
            resposta.session_id = msg.data.get("session_id") or resposta.session_id
            real = msg.data.get("model")
            if real and real != resposta.modelo:
                resposta.modelo = str(real)
                registro(f"modelo: {real}", prd=pedido.prd, papel=pedido.papel, projeto=pedido.projeto,
                         tipo="sessao_modelo", sessao=pedido.sessao, modelo=str(real))
            if msg.data.get("apiKeySource") not in (None, "none"):
                resposta.erro = "a sessão usaria uma chave de API, não a assinatura"
                resposta.tipo_erro = erros.AUTENTICACAO
                break
        elif isinstance(msg, RateLimitEvent):
            quota.atualizar(dict(msg.rate_limit_info.raw))
            if quota.rejeitado:
                resposta.sem_quota = True
                resposta.tipo_erro = erros.QUOTA
        elif isinstance(msg, AssistantMessage):
            for bloco in msg.content:
                if isinstance(bloco, ToolUseBlock):
                    feed.ferramenta(_resumo_ferramenta(bloco.name, bloco.input, pedido.cwd), bloco.name, _alvo(bloco.name, bloco.input, pedido.cwd))
                elif isinstance(bloco, TextBlock) and bloco.text.strip():
                    textos.append(bloco.text)
                    feed.fala(bloco.text, mostrar=detalhe)
        elif isinstance(msg, ResultMessage):
            resposta.session_id = msg.session_id or resposta.session_id
            total, entrada, cache, saida = tokens_do_uso(msg.usage)
            resposta.somar_tokens(Resposta(tokens=total, tokens_entrada=entrada, tokens_cache=cache, tokens_saida=saida))
            if msg.is_error:
                resposta.erro = "; ".join(msg.errors or []) or f"erro na sessão ({msg.subtype})"
                status_http = getattr(msg, "api_error_status", None)
                if not resposta.sem_quota:
                    resposta.tipo_erro = erros.classificar(status_http, resposta.erro)
            if msg.result:
                textos.append(msg.result)
    resposta.texto = textos[-1] if textos else ""
    if resposta.tipo_erro == erros.QUOTA:
        resposta.sem_quota = True
    return resposta, status_http


async def rodar(pedido: Pedido, registro: Callable, quota: Quota, detalhe: bool = False) -> Resposta:
    """Roda a sessão (com as novas tentativas de erro transitório). Não registra o fim: isso é do executor."""
    feed = Feed.do_pedido(registro, pedido)
    inicio = time.monotonic()
    soma = Resposta()
    tentativas = list(erros.ESPERAS_TRANSITORIO)
    while True:
        resposta, status = await _uma_vez(pedido, registro, quota, detalhe, feed)
        soma.somar_tokens(resposta)
        if resposta.tipo_erro == erros.TRANSITORIO and not resposta.sem_quota:
            if tentativas:
                espera = tentativas.pop(0)
                feed.fechar()
                registro(f"erro transitório ({status or '?'}): nova tentativa em {espera}s", prd=pedido.prd, papel=pedido.papel,
                         projeto=pedido.projeto, sessao=pedido.sessao)
                await anyio.sleep(espera)
                if resposta.session_id:
                    pedido.resume = resposta.session_id
                continue
            if status == 429:  # 429 que não passa depois das tentativas = limite da conta
                resposta.tipo_erro, resposta.sem_quota = erros.QUOTA, True
        break
    feed.fechar()
    resposta.texto_sessao = "\n\n".join(feed.falas + ([resposta.texto] if resposta.texto and resposta.texto not in feed.falas else []))
    resposta.tokens, resposta.tokens_entrada, resposta.tokens_cache, resposta.tokens_saida = (
        soma.tokens, soma.tokens_entrada, soma.tokens_cache, soma.tokens_saida
    )
    resposta.minutos = round((time.monotonic() - inicio) / 60, 1)
    return resposta
