"""O retrato que o painel desenha: projetos, PRDs com a cascata de sessões, Inbox e turno.

Tudo é lido do que já existe (backlog, estado, log de eventos, `~/.jig/`); nada aqui escreve,
exceto o estado da Inbox em `~/.jig/painel.json` (visto/não lido). A chave de cada PRD é
`projeto/PRD-xxx`, porque os ids se repetem entre repositórios.

Regras de exibição:
- tokens nunca somam modelos diferentes: a unidade é harness · modelo, com entrada, cache e saída;
- o modelo é sempre o nome real que o harness informou;
- uma sessão "falhou" quando uma verificação ou um veredito posterior aponta para ela; "erro" é erro
  do harness; "espera" é o PRD esperando você, do estacionamento até a resposta.
"""

from __future__ import annotations

import json
import os
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from jig import skills as skillsmod
from jig import caminhos, camadas, config, handoff, memoria, prd as prdmod, regras as regrasmod, troca
from jig.estado import EstadoCorrompido, EstadoPrd
from jig.eventos import LeitorLog
from jig.registro import home_jig, listar as listar_projetos
from jig.runtime.base import PAPEIS, harness_de
from jig.trava import arquivo_parar, trava_ativa

DIAS = 14  # quanto do log o retrato lê
_leitor = LeitorLog()

STATUS_UI = {
    "rascunho": "rascunho",
    "pronto": "fila",
    "na-fila": "fila",
    "em-execucao": "fila",  # vira "rodando" se for o PRD do turno
    "estacionado": "espera",
    "pr-aberto": "revisar",
}


# ---------------------------------------------------------------- estado da Inbox


def arquivo_painel() -> Path:
    return home_jig() / "painel.json"


def ler_painel() -> dict:
    try:
        dados = json.loads(arquivo_painel().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        dados = {}
    dados.setdefault("vistos", [])
    return dados


def marcar_visto(ids: list[str]) -> None:
    dados = ler_painel()
    vistos = list(dict.fromkeys(dados["vistos"] + [i for i in ids if i]))[-500:]
    dados["vistos"] = vistos
    c = arquivo_painel()
    c.parent.mkdir(parents=True, exist_ok=True)
    tmp = c.with_name(c.name + ".tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, c)


# ---------------------------------------------------------------- eventos → sessões


def eventos(dias: int = DIAS) -> list[dict]:
    return _leitor.eventos(dias)


def _nome_span(ini: dict) -> tuple[str, str]:
    papel, tarefa, rotulo, rodada = ini.get("papel"), ini.get("tarefa") or "", ini.get("rotulo") or "", ini.get("rodada")
    if papel == "advisor" and tarefa == "spec":
        return "advisor", rotulo or "revisão"
    if papel == "advisor":
        return tarefa or "advisor", rotulo or "advisor"
    if papel == "tech-lead":
        return "spec", "" if rotulo == "spec" else rotulo
    if papel == "auditor":
        return tarefa or "auditor", "auditor" + (f" r{rodada}" if rodada and rodada > 1 else "")
    return tarefa or papel or "?", f"r{rodada}" if rodada and rodada > 1 else rotulo


def sessoes(evs: list[dict]) -> dict[tuple[str, str], list[dict]]:
    """{(projeto, PRD): [span]} a partir dos eventos, na ordem em que começaram."""
    spans: dict[str, dict] = {}
    por_prd: dict[tuple[str, str], list[dict]] = defaultdict(list)
    esperas: dict[tuple[str, str], dict] = {}
    for e in evs:
        tipo, sid = e.get("tipo"), e.get("sessao")
        chave = (e.get("projeto") or "", e.get("prd") or "")
        if tipo == "sessao_inicio" and sid:
            nome, sub = _nome_span(e)
            s = {"id": sid, "nome": nome, "sub": sub, "papel": e.get("papel"), "harness": e.get("harness") or harness_de(e.get("provider", "anthropic")),
                 "modelo": e.get("modelo") or "", "ini": e.get("hora"), "fim": None, "tokens": 0, "tokens_entrada": None,
                 "tokens_cache": None, "tokens_saida": None, "minutos": 0, "res": "rodando", "erro": "", "tarefa": e.get("tarefa") or "",
                 "rodada": e.get("rodada"), "handoff": e.get("handoff"), "memoria_tokens": e.get("memoria_tokens") or 0,
                 "regras": e.get("regras") or [], "n_logs": 0}
            spans[sid] = s
            por_prd[chave].append(s)
            if chave in esperas and esperas[chave]["fim"] is None:
                esperas[chave]["fim"] = e.get("hora")
        elif tipo == "sessao_modelo" and sid in spans:
            spans[sid]["modelo"] = e.get("modelo") or spans[sid]["modelo"]
        elif tipo == "sessao_fim" and sid in spans:
            s = spans[sid]
            s.update(fim=e.get("hora"), tokens=e.get("tokens") or 0, tokens_entrada=e.get("tokens_entrada"),
                     tokens_cache=e.get("tokens_cache"), tokens_saida=e.get("tokens_saida"), minutos=e.get("minutos") or 0,
                     modelo=e.get("modelo") or s["modelo"], erro=e.get("erro") or "",
                     res="erro" if e.get("resultado") == "erro" else ("falhou" if s["res"] == "falhou" else "ok"))
        elif tipo in ("verificacao", "veredito") and sid in spans:
            falhou = (tipo == "verificacao" and e.get("ok") is False) or (tipo == "veredito" and e.get("resultado") in ("reprovado", "bloqueio"))
            if falhou and spans[sid]["res"] in ("ok", "rodando"):
                spans[sid]["res"] = "falhou"
            if falhou:
                spans[sid]["motivo"] = e.get("motivo") or (e.get("texto") if tipo == "verificacao" else "") or spans[sid].get("motivo", "")
        elif tipo == "estacionado":
            pend = e.get("pendencia") or {}
            s = {"id": f"espera-{chave[1]}-{e.get('hora')}", "nome": "você", "sub": "decisão", "papel": "você", "harness": "espera",
                 "modelo": "", "ini": e.get("hora"), "fim": None, "tokens": 0, "minutos": 0, "res": "espera",
                 "erro": "", "tarefa": (pend.get("onde_parou") or {}).get("tarefa") or "", "texto": pend.get("pergunta") or e.get("texto", ""),
                 "n_logs": 0}
            esperas[chave] = s
            por_prd[chave].append(s)
        elif tipo == "resposta" and chave in esperas and esperas[chave]["fim"] is None:
            esperas[chave]["fim"] = e.get("hora")
        if sid in spans and tipo not in ("sessao_inicio",):
            spans[sid]["n_logs"] += 1
    return por_prd


def logs_da_sessao(sid: str, dias: int = DIAS) -> list[dict]:
    """As linhas do log de uma sessão (para o painel), na ordem."""
    return [{"hora": e.get("hora"), "texto": e.get("texto", ""), "tipo": e.get("tipo") or "", "ok": e.get("ok"),
             "papel": e.get("papel") or "", "resultado": e.get("resultado") or "", "motivo": e.get("motivo") or ""}
            for e in eventos(dias) if e.get("sessao") == sid]


def tokens_por_modelo(spans: list[dict]) -> list[dict]:
    """Por harness · modelo (nunca somando modelos diferentes)."""
    soma: dict[tuple[str, str], dict] = {}
    for s in spans:
        if s.get("harness") == "espera" or not s.get("tokens"):
            continue
        k = (s["harness"], s.get("modelo") or "?")
        t = soma.setdefault(k, {"harness": k[0], "modelo": k[1], "entrada": 0, "cache": 0, "saida": 0, "total": 0, "sessoes": 0, "separado": True})
        t["total"] += s["tokens"]
        t["sessoes"] += 1
        if s.get("tokens_entrada") is None:
            t["separado"] = False
        else:
            t["entrada"] += s["tokens_entrada"] or 0
            t["cache"] += s["tokens_cache"] or 0
            t["saida"] += s["tokens_saida"] or 0
    return sorted(soma.values(), key=lambda x: (x["harness"], -x["total"]))


# ---------------------------------------------------------------- equipe e modelos


def modelos_vistos(evs: list[dict]) -> dict[tuple[str, str, str], str]:
    """(projeto, papel, harness) → o último modelo real visto (para quando o config deixa o padrão do harness)."""
    vistos: dict[tuple[str, str, str], str] = {}
    for e in evs:
        if e.get("tipo") in ("sessao_fim", "sessao_modelo") and e.get("modelo"):
            vistos[(e.get("projeto") or "", e.get("papel") or "", e.get("harness") or "")] = e["modelo"]
            vistos[("", "", e.get("harness") or "")] = e["modelo"]
    return vistos


APELIDOS_CLAUDE = ("", "opus", "sonnet", "haiku", "default")


def _nome_modelo(modelo: str, harness: str, projeto: str, papel: str, vistos: dict) -> str:
    """O nome real do modelo: o configurado, ou o último que o harness informou quando o config usa
    o padrão do Claude Code ou um apelido (opus, sonnet)."""
    if modelo and not (harness == "claude-code" and modelo.lower() in APELIDOS_CLAUDE):
        return modelo
    visto = vistos.get((projeto, papel, harness))
    if visto:
        return visto
    return modelo or vistos.get(("", "", harness)) or "definido pelo Claude Code"


NOMES_PROVEDOR = {"anthropic": "Anthropic", "openrouter": "OpenRouter", "google": "Google", "databricks": "Databricks",
                  "openai": "OpenAI", "azure": "Azure", "bedrock": "Amazon Bedrock", "vertex": "Vertex AI", "ollama": "Ollama"}


def nome_provedor(provider: str) -> str:
    """Nome de exibição do provedor; um id desconhecido aparece como está no config."""
    return NOMES_PROVEDOR.get((provider or "").lower(), provider or "")


def provedores(cfg: dict) -> dict[str, set[str]]:
    """Harness → ids dos provedores que o config usa nele (papéis, fallbacks e [harness.*])."""
    usados: dict[str, set[str]] = {}
    for papel in PAPEIS:
        m = config.modelo_do_papel(cfg, papel)
        for prov in (m.provider, m.fallback_provider if m.tem_fallback else ""):
            if prov:
                usados.setdefault(harness_de(prov), set()).add(prov)
    extra = (cfg.get("harness") or {}).get("opencode", {}).get("provider")
    if extra:
        usados.setdefault(harness_de(extra), set()).add(extra)
    return usados


def equipe(cfg: dict, projeto: str, vistos: dict, raiz: Path | None = None) -> dict[str, dict]:
    saida = {}
    for papel in PAPEIS:
        m = config.modelo_do_papel(cfg, papel)
        h = harness_de(m.provider)
        fb = None
        if m.tem_fallback:
            hf = harness_de(m.fallback_provider)
            fb = {"harness": hf, "provider": m.fallback_provider, "provedor": nome_provedor(m.fallback_provider), "modelo": _nome_modelo(m.fallback_model, hf, projeto, papel, vistos)}
        saida[papel] = {"harness": h, "provider": m.provider, "provedor": nome_provedor(m.provider), "modelo": _nome_modelo(m.model, h, projeto, papel, vistos), "fallback": fb}
        if raiz is not None:  # skills: None = todas as do projeto; faltando = nomes do config que não existem
            secao = config.SECOES_PAPEL.get(papel, papel)
            saida[papel].update(skills=skillsmod.permitidas(cfg, papel, raiz),
                                skills_faltando=skillsmod.desconhecidas(cfg, raiz).get(secao, []))
    return saida


def harness_no_prd(cfg: dict, estado: EstadoPrd, projeto: str, papel: str, vistos: dict) -> dict:
    """Harness · modelo atual do papel neste PRD, com a marca de troca e o outro harness possível."""
    atual = troca.harness_atual(cfg, estado, papel)
    alvo = config.alvo_no_harness(cfg, papel, atual)
    modelo = _nome_modelo(alvo[1] if alvo else "", atual, projeto, papel, vistos)
    outro = "opencode" if atual == "claude-code" else "claude-code"
    return {"harness": atual, "modelo": modelo, "trocado": papel in (estado.harness_override or {}),
            "outro": outro, "pode_trocar": config.alvo_no_harness(cfg, papel, outro) is not None}


# ---------------------------------------------------------------- o retrato


def _turno(evs: list[dict]) -> dict:
    trava = trava_ativa()
    estado = "parado"
    if trava is not None:
        estado = "parando" if arquivo_parar().exists() else "rodando"
    atual: dict = {}
    for e in reversed(evs):
        if e.get("tipo") == "turno_inicio":
            break
        if e.get("tipo") == "sessao_inicio":
            atual = {"projeto": e.get("projeto"), "prd": e.get("prd"), "tarefa": e.get("tarefa"), "papel": e.get("papel"),
                     "harness": e.get("harness"), "desde": e.get("hora")}
            break
    inicio = next((e.get("hora") for e in reversed(evs) if e.get("tipo") == "turno_inicio"), None)
    return {"estado": estado, "inicio": inicio if estado != "parado" else None, **(atual if estado != "parado" else {})}


def _quando(evs: list[dict], tipo: str, projeto: str, prd_id: str) -> str | None:
    for e in reversed(evs):
        if e.get("tipo") == tipo and e.get("projeto") == projeto and e.get("prd") == prd_id:
            return e.get("hora")
    return None


def retrato() -> dict:
    from jig.executor import tarefas as ler_tarefas  # import tardio: o executor importa muita coisa

    evs = eventos()
    vistos = modelos_vistos(evs)
    por_prd = sessoes(evs)
    turno = _turno(evs)
    painel = ler_painel()
    lidos = set(painel["vistos"])
    projetos, prds, inbox = [], [], []
    usados: dict[str, set[str]] = {}
    fim = next((e for e in reversed(evs) if e.get("tipo") == "turno_fim"), None)
    # o que o último turno pulou por dependência (sem chamar o gh a cada leitura do painel)
    bloqueios = {b.get("prd"): b for b in ((fim or {}).get("bloqueados") or [])}
    for proj in listar_projetos():
        nome, raiz = proj["nome"], Path(proj["caminho"])
        base = {"nome": nome, "caminho": str(raiz), "id": caminhos.id_projeto(raiz), "pendencias": 0, "ok": True}
        if not (raiz / ".jig" / "config.toml").exists():
            projetos.append({**base, "ok": False, "erro": "sem .jig/config.toml (rode jig init)", "equipe": {}})
            continue
        try:
            cfg = config.carregar(raiz)
        except Exception as e:  # config quebrado não derruba o painel
            projetos.append({**base, "ok": False, "erro": f"config.toml inválido: {e}", "equipe": {}})
            continue
        base["equipe"] = equipe(cfg, nome, vistos, raiz)
        for h, ps in provedores(cfg).items():
            usados.setdefault(h, set()).update(ps)
        backlog = raiz / ".jig" / "backlog"
        lista = prdmod.listar(backlog)
        abertos = [h for h in handoff.listar(raiz) if h.get("status") == "aberto"]
        ids = {p.id for p in lista}
        for p in lista:
            key = f"{nome}/{p.id}"
            try:
                estado = EstadoPrd.carregar(raiz, p.id)
                erro_estado = ""
            except EstadoCorrompido as e:
                estado, erro_estado = EstadoPrd(), str(e)
            status = STATUS_UI.get(p.status, p.status)
            if p.status == "em-execucao" and turno.get("prd") == p.id and turno.get("projeto") == nome:
                status = "rodando"
            plano = raiz / ".jig" / "worktrees" / p.id / "docs" / "jig" / p.id / "plano.md"
            tarefas = [{"id": t, "titulo": titulo, "feita": t in estado.feitas or feita, "pulada": t in estado.puladas}
                       for t, titulo, feita in ler_tarefas(plano.read_text(encoding="utf-8") if plano.exists() else "")]
            spans = por_prd.get((nome, p.id), [])
            # uma espera só fica aberta se o PRD ainda está estacionado
            for s in spans:
                if s["res"] == "espera" and s["fim"] is None and p.status != "estacionado":
                    s["fim"] = s["ini"]
            checagem = {"erros": [], "avisos": []}
            if p.status == "rascunho":
                r = prdmod.checar(p, ids)
                checagem = {"erros": r.erros, "avisos": r.avisos}
            item = {
                "key": key, "proj": nome, "id": p.id, "titulo": p.titulo, "tipo": p.tipo, "tamanho": str(p.meta.get("tamanho", "")),
                "prioridade": p.meta.get("prioridade"), "ordem": p.meta.get("ordem"), "status": status, "status_prd": p.status,
                "pr": estado.pr, "fase": estado.fase, "ativa": estado.tarefa_ativa, "rodada": estado.rodada_atual if estado.tarefa_ativa else None,
                "tarefas": tarefas, "pendencia": estado.pendencia, "respostas": estado.respostas, "decisoes": estado.decisoes,
                "checagem": checagem, "erro_estado": erro_estado, "spans": spans,
                "harness": {papel: harness_no_prd(cfg, estado, nome, papel, vistos) for papel in PAPEIS},
                "override": estado.harness_override, "troca_pendente": troca.pendentes(raiz, p.id, consumir=False),
                "handoffs_abertos": [{"id": h["id"], "papel": h.get("papel")} for h in abertos if h.get("prd") == p.id],
                "tokens": tokens_por_modelo(spans),
                "minutos_agente": round(sum(s.get("minutos") or 0 for s in spans if s["harness"] != "espera"), 1),
                "rodadas_extras": sum(1 for s in spans if s["papel"] == "developer" and (s.get("rodada") or 1) > 1),
                "arquivo": str(p.caminho),
                "bloqueio": (bloqueios.get(key) or {}).get("motivo", "") if p.status in ("pronto", "na-fila") else "",
                "bloqueio_dep": (bloqueios.get(key) or {}).get("dep", "") if p.status in ("pronto", "na-fila") else "",
            }
            prds.append(item)
            if p.status == "estacionado" and estado.pendencia:
                inbox.append({"id": f"pend:{key}", "tipo": "pend", "prd": key, "proj": nome,
                              "t": _quando(evs, "estacionado", nome, p.id), "lido": False})
                base["pendencias"] += 1
            if p.status == "pr-aberto" and f"pr:{key}" not in lidos:
                inbox.append({"id": f"pr:{key}", "tipo": "pr", "prd": key, "proj": nome,
                              "t": _quando(evs, "pr_pronto", nome, p.id), "lido": False})
                base["pendencias"] += 1
        for prop in regrasmod.propostas(raiz):
            inbox.append({"id": f"regra:{nome}/{prop.id}", "tipo": "regra", "regra": prop.id, "proj": nome,
                          "prd": f"{nome}/{prop.prd}" if prop.prd else None, "t": prop.criada, "lido": False})
            base["pendencias"] += 1
        projetos.append(base)
    if fim is not None and f"fim:{fim.get('hora')}" not in lidos and turno["estado"] == "parado":
        inbox.append({"id": f"fim:{fim.get('hora')}", "tipo": "fim", "t": fim.get("hora"), "lido": False, "proj": None,
                      "motivo": fim.get("motivo") or "", "prs": fim.get("prs") or [], "estacionados": fim.get("estacionados") or [],
                      "bloqueados": fim.get("bloqueados") or []})
    inbox.sort(key=lambda i: i.get("t") or "", reverse=True)
    # harness → provedores configurados, para o painel mostrar "OpenCode · OpenRouter" sem nome fixo
    harnesses = {h: sorted({nome_provedor(p) for p in ps}) for h, ps in usados.items()}
    return {"agora": datetime.now().isoformat(timespec="seconds"), "turno": turno, "projetos": projetos, "prds": prds, "inbox": inbox,
            "harnesses": harnesses}


# ---------------------------------------------------------------- tokens


MAX_DIAS_TOKENS = 366


def _dia(texto: str | None, padrao: date) -> date:
    try:
        return date.fromisoformat(str(texto)[:10]) if texto else padrao
    except ValueError:
        return padrao


def tokens(desde: str | None = None, ate: str | None = None, custo_por_sessao=None) -> dict:
    """Uma linha por sessão do Jig no período (e por modelo, quando o tokscale detalha):
    as do /prd (fase "prd", pelos IDs em `sessoes_prd` de cada PRD) e as que o Jig abriu (fase
    "exec"). O painel filtra e soma por PRD, projeto e modelo. O custo vem do tokscale, pelo ID da
    sessão; sem ele (ou para logs antigos sem ID), fica `None` e valem os tokens do Jig.
    Uma sessão retomada (mesmo ID em várias sessões do Jig) conta uma vez só, no primeiro dia."""
    if custo_por_sessao is None:
        from jig.tokscale import por_sessao as custo_por_sessao
    hoje = date.today()
    d_ate = min(_dia(ate, hoje), hoje)
    d_desde = max(_dia(desde, d_ate - timedelta(days=6)), hoje - timedelta(days=MAX_DIAS_TOKENS - 1))
    if d_desde > d_ate:
        d_desde, d_ate = d_ate, d_desde
    a, b = d_desde.isoformat(), d_ate.isoformat()

    unidades: dict[str, dict] = {}
    evs = eventos((hoje - d_desde).days + 1)
    for e in evs:
        if e.get("tipo") != "sessao_fim" or not (e.get("tokens") or e.get("sessao_harness")):
            continue
        h = e.get("harness") or harness_de(e.get("provider", "anthropic"))
        chave = f"{h}:{e['sessao_harness']}" if e.get("sessao_harness") else f"jig:{e.get('sessao')}"
        u = unidades.get(chave)
        if u is None:
            u = unidades[chave] = {"id": e.get("sessao_harness") or "", "prd": f"{e.get('projeto') or '?'}/{e.get('prd') or '?'}",
                                   "projeto": e.get("projeto") or "?", "fase": "exec", "harness": h, "dia": str(e.get("hora", ""))[:10],
                                   "modelos": {}}
        m = u["modelos"].setdefault(e.get("modelo") or "?", {"entrada": 0, "cache": 0, "saida": 0, "total": 0})
        m["total"] += int(e.get("tokens") or 0)
        m["entrada"] += int(e.get("tokens_entrada") or 0)
        m["cache"] += int(e.get("tokens_cache") or 0)
        m["saida"] += int(e.get("tokens_saida") or 0)

    prds: dict[str, dict] = {}
    for proj in listar_projetos():
        backlog = Path(proj["caminho"]) / ".jig" / "backlog"
        try:
            lista = prdmod.listar(backlog)
        except (OSError, ValueError):
            continue
        for p in lista:
            key = f"{proj['nome']}/{p.id}"
            prds[key] = {"titulo": p.titulo, "status": STATUS_UI.get(p.status, p.status)}
            for s in prdmod.sessoes_prd(p):
                unidades.setdefault(f"prd:{s['id']}", {"id": s["id"], "prd": key, "projeto": proj["nome"], "fase": "prd",
                                                       "harness": "claude-code", "dia": s["dia"], "modelos": {}})
    t = _turno(evs)
    if t.get("estado") != "parado" and t.get("prd") and f"{t.get('projeto')}/{t['prd']}" in prds:
        prds[f"{t.get('projeto')}/{t['prd']}"]["status"] = "rodando"

    for chave, u in unidades.items():
        u["sid"] = chave
    no_periodo = [u for u in unidades.values() if a <= u["dia"] <= b]
    ids = {u["id"] for u in no_periodo if u["id"]}
    custo = custo_por_sessao(a, b) if ids else {"disponivel": True, "erro": "", "dica": "", "sessoes": {}}
    detalhe = custo.get("sessoes") or {}

    sessoes = []
    for u in no_periodo:
        base = {"sid": u["sid"], "prd": u["prd"], "projeto": u["projeto"], "fase": u["fase"], "dia": u["dia"], "harness": u["harness"]}
        linhas = detalhe.get(u["id"]) if u["id"] else None
        if linhas:
            sessoes += [{**base, "modelo": ln["modelo"], "entrada": ln["entrada"], "cache": ln["cache"], "saida": ln["saida"],
                         "custo": ln["custo"]} for ln in linhas]
            continue
        for modelo, m in u["modelos"].items():  # sem o tokscale: os tokens que o Jig registrou, sem custo
            separado = m["entrada"] + m["cache"] + m["saida"]
            sessoes.append({**base, "modelo": modelo, "entrada": m["entrada"] if separado else m["total"], "cache": m["cache"],
                            "saida": m["saida"], "custo": None})
    sessoes.sort(key=lambda x: (x["dia"], x["prd"]))
    return {"desde": a, "ate": b, "sessoes": sessoes, "prds": prds,
            "custo": {k: custo.get(k, "") for k in ("disponivel", "erro", "dica")}}


# ---------------------------------------------------------------- agentes, regras e memória


def _projeto(nome: str | None) -> tuple[str, Path]:
    lista = listar_projetos()
    achado = next((p for p in lista if p["nome"] == nome), None) if nome else (lista[0] if lista else None)
    if achado is None:
        raise KeyError(f"projeto não registrado: {nome}")
    return achado["nome"], Path(achado["caminho"])


def agentes(projeto: str | None) -> dict:
    """Por papel: harness, modelo, fallback, as camadas e o prompt final (com a tarefa como marcador)."""
    nome, raiz = _projeto(projeto)
    cfg = config.carregar(raiz)
    vistos = modelos_vistos(eventos())
    eq = equipe(cfg, nome, vistos, raiz)
    papeis = {}
    for papel in PAPEIS:
        mem = memoria.resumo(raiz, papel)
        lista, final = camadas.montar(papel, raiz, camadas.MARCADOR_TAREFA, regrasmod.para_prompt(raiz, papel), mem.texto,
                                      skillsmod.permitidas(cfg, papel, raiz))
        papeis[papel] = {**eq[papel], "camadas": [c.como_dict() for c in lista], "prompt": final,
                         "memoria_tokens": mem.tokens, "regras": len(regrasmod.ativas_para(raiz, papel))}
    return {"projeto": nome, "pasta_pessoal": str(caminhos.pasta_projeto(raiz)), "papeis": papeis}


def lista_regras() -> dict:
    """Propostas primeiro, depois as ativas (de cada projeto e as globais), com as métricas."""
    met = regrasmod.metricas(eventos(60))
    propostas, ativas, excesso, globais_vistas = [], [], [], set()
    for proj in listar_projetos():
        raiz = Path(proj["caminho"])
        for p in regrasmod.propostas(raiz):
            propostas.append({**p.como_dict(), "proj": proj["nome"], "key": f"{proj['nome']}/{p.id}"})
        for r in regrasmod.todas(raiz):
            if r.escopo == "global":
                if r.id in globais_vistas:
                    continue
                globais_vistas.add(r.id)
            m = met.get(r.id, {"sessoes": 0, "evitadas": 0})
            ativas.append({**r.como_dict(), "proj": proj["nome"] if r.escopo == "projeto" else None, **m})
        for papel, n in regrasmod.excesso(raiz).items():
            excesso.append({"proj": proj["nome"], "papel": papel, "n": n, "limite": regrasmod.LIMITE_POR_PAPEL,
                            "arquivo": str(regrasmod.arquivo_projeto(raiz))})
    return {"propostas": propostas, "ativas": ativas, "excesso": excesso, "arquivo_global": str(regrasmod.arquivo_global())}


def lista_memoria(projeto: str | None) -> dict:
    nome, raiz = _projeto(projeto)
    return {"projeto": nome, "pasta": str(memoria.pasta(raiz)), "handoffs": handoff.listar(raiz), "paginas": memoria.paginas_info(raiz)}
