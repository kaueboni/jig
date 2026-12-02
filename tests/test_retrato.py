"""O retrato do painel e os endpoints de leitura (tokens, agentes, regras, memória)."""

import anyio
from typer.testing import CliRunner

from jig import camadas, eventos, executor, retrato, regras
from jig.cli import app
from jig.runtime.base import Resposta

from test_executor import Roteiro, _git, projeto  # noqa: F401
from test_hitl import Bloqueia
from test_prd import PRONTO


def _rodar_com_log(roteiro, **kw):
    """Roda o turno gravando o log de verdade em ~/.jig/logs (o retrato lê de lá)."""
    reg = eventos.Registro(mostrar=None)
    return anyio.run(lambda: executor.rodar_turno(roteiro, reg, sem_pr=True, **kw))


class ComModelo(Roteiro):
    async def __call__(self, pedido, quota):
        r = await super().__call__(pedido, quota)
        r.tokens, r.tokens_entrada, r.tokens_cache, r.tokens_saida = 1000, 600, 300, 100
        r.modelo = "claude-opus-5-5" if pedido.papel in ("tech-lead", "advisor") else "claude-sonnet-5-5"
        return r


def _prd(dados, key):
    return next(p for p in dados["prds"] if p["key"] == key)


def test_retrato_com_cascata_tokens_e_inbox(projeto):
    _rodar_com_log(ComModelo(auditor=["falta teste\nVEREDITO: REPROVADO", "VEREDITO: APROVADO"]))
    dados = retrato.retrato()
    assert dados["turno"]["estado"] == "parado"
    assert [p["nome"] for p in dados["projetos"]] == ["app"]
    p = _prd(dados, "app/PRD-001")
    assert p["status"] == "espera" and p["pendencia"]["tipo"] == "sem-github"
    assert [t["id"] for t in p["tarefas"]] == ["T1", "T2"] and all(t["feita"] for t in p["tarefas"])
    nomes = [(s["nome"], s["sub"]) for s in p["spans"]]
    assert nomes[:4] == [("spec", ""), ("advisor", "revisão"), ("T1", ""), ("T1", "auditor")]
    dev1 = next(s for s in p["spans"] if s["nome"] == "T1" and s["papel"] == "developer")
    assert dev1["res"] == "falhou" and dev1["harness"] == "claude-code" and dev1["modelo"] == "claude-sonnet-5-5"
    assert any(s["nome"] == "T1" and s["sub"] == "r2" and s["res"] == "ok" for s in p["spans"])
    assert p["spans"][-1]["res"] == "espera" and p["spans"][-1]["fim"] is None
    # tokens por harness · modelo, sem somar modelos diferentes
    assert {(t["harness"], t["modelo"]) for t in p["tokens"]} == {("claude-code", "claude-opus-5-5"), ("claude-code", "claude-sonnet-5-5")}
    opus = next(t for t in p["tokens"] if t["modelo"] == "claude-opus-5-5")
    assert (opus["sessoes"], opus["entrada"], opus["cache"], opus["saida"], opus["total"]) == (2, 1200, 600, 200, 2000)
    assert p["rodadas_extras"] == 1
    assert p["harness"]["developer"] == {"harness": "claude-code", "modelo": "claude-sonnet-5-5", "trocado": False,
                                         "outro": "opencode", "pode_trocar": True}
    assert {i["tipo"] for i in dados["inbox"]} == {"fim", "pend"} and dados["projetos"][0]["pendencias"] == 1


def test_inbox_junta_projetos_e_marca_visto(projeto, tmp_path):
    _rodar_com_log(Bloqueia())
    # segundo projeto com o mesmo PRD-001
    outro = tmp_path / "loja"
    outro.mkdir()
    _git(outro, "init", "-q", "-b", "main")
    _git(outro, "config", "user.email", "t@t")
    _git(outro, "config", "user.name", "t")
    (outro / "a.txt").write_text("a")
    _git(outro, "add", ".")
    _git(outro, "commit", "-qm", "x")
    from jig import registro, projeto as projmod
    d = projmod.detectar(outro)
    projmod.criar_pasta(d)
    registro.registrar(outro, "loja")
    (outro / ".jig" / "backlog" / "PRD-001-x.md").write_text(PRONTO.replace("status: rascunho", "status: pr-aberto"), encoding="utf-8")
    dados = retrato.retrato()
    assert {p["key"] for p in dados["prds"]} == {"app/PRD-001", "loja/PRD-001"}
    tipos = {(i["tipo"], i.get("prd")) for i in dados["inbox"]}
    assert ("pend", "app/PRD-001") in tipos and ("pr", "loja/PRD-001") in tipos
    retrato.marcar_visto(["pr:loja/PRD-001"])
    assert ("pr", "loja/PRD-001") not in {(i["tipo"], i.get("prd")) for i in retrato.retrato()["inbox"]}


def _sem_tokscale(desde, ate):
    return {"disponivel": False, "erro": "", "dica": "instale", "sessoes": {}}


def test_tokens_sessoes_do_jig_sem_tokscale(projeto):
    _rodar_com_log(ComModelo())
    t = retrato.tokens(custo_por_sessao=_sem_tokscale)
    assert t["custo"]["disponivel"] is False and t["ate"] >= t["desde"]
    assert {x["fase"] for x in t["sessoes"]} == {"exec"} and all(x["custo"] is None for x in t["sessoes"])
    assert {x["prd"] for x in t["sessoes"]} == {"app/PRD-001"} and t["prds"]["app/PRD-001"]["titulo"]
    # sessões retomadas (mesmo ID do harness) contam uma vez, com os tokens de todas as rodadas
    fins = [e for e in retrato.eventos() if e.get("tipo") == "sessao_fim"]
    assert all(e.get("sessao_harness") for e in fins)
    ids = {(e["harness"], e["sessao_harness"]) for e in fins}
    assert len({x["sid"] for x in t["sessoes"]}) == len(ids) < len(fins)
    assert sum(x["entrada"] for x in t["sessoes"]) == sum(e["tokens_entrada"] for e in fins)


def test_tokens_com_custo_do_tokscale_e_sessao_do_prd(projeto):
    from jig import prd as prdmod

    _rodar_com_log(ComModelo())
    caminho = next((projeto / ".jig" / "backlog").glob("PRD-001-*.md"))
    assert prdmod.anotar_sessao(caminho, "sessao-do-prd-1")
    pedidos = []

    def tokscale_falso(desde, ate):
        pedidos.append((desde, ate))
        return {"disponivel": True, "erro": "", "dica": "", "sessoes": {
            "s-dev": [{"modelo": "claude-sonnet-5-5", "entrada": 10, "cache": 20, "saida": 5, "custo": 1.5},
                      {"modelo": "claude-haiku-5-5", "entrada": 1, "cache": 0, "saida": 1, "custo": 0.25}],
            "sessao-do-prd-1": [{"modelo": "claude-opus-5-5", "entrada": 7, "cache": 0, "saida": 3, "custo": 2.0}]}}
    t = retrato.tokens(custo_por_sessao=tokscale_falso)
    assert pedidos and t["custo"]["disponivel"]
    spec = [x for x in t["sessoes"] if x["fase"] == "prd"]
    assert len(spec) == 1 and spec[0]["custo"] == 2.0 and spec[0]["prd"] == "app/PRD-001" and spec[0]["harness"] == "claude-code"
    dev = [x for x in t["sessoes"] if x["custo"] in (1.5, 0.25)]
    assert {x["modelo"] for x in dev} == {"claude-sonnet-5-5", "claude-haiku-5-5"} and len({x["sid"] for x in dev}) == 1
    sem_dado = [x for x in t["sessoes"] if x["custo"] is None]
    assert sem_dado and all(x["fase"] == "exec" for x in sem_dado)  # s-tl, s-adv, s-aud: o tokscale não achou


def test_tokens_respeita_o_periodo(projeto):
    _rodar_com_log(ComModelo())
    assert retrato.tokens("2020-01-01", "2020-01-31", custo_por_sessao=_sem_tokscale)["sessoes"] == []


def test_agentes_mostra_o_prompt_identico_ao_do_executor(projeto):
    roteiro = Roteiro()
    _rodar_com_log(roteiro)
    aud = [p for p in roteiro.pedidos if p.papel == "auditor"][-1]
    dados = retrato.agentes("app")
    papel = dados["papeis"]["auditor"]
    assert [c["chave"] for c in papel["camadas"]] == ["processo", "globais", "projeto", "regras", "memoria", "tarefa"]
    tarefa = aud.prompt.split("## Tarefa\n\n", 1)[1].rstrip("\n")
    assert papel["prompt"].replace(camadas.MARCADOR_TAREFA, tarefa) == aud.prompt
    assert "## Memória" in papel["prompt"] and "Comandos" in papel["prompt"]
    assert papel["harness"] == "claude-code" and papel["fallback"]["harness"] == "opencode"


def test_regras_e_memoria(projeto):
    _rodar_com_log(Roteiro())
    p = regras.registrar_proposta(projeto, "Use centavos.", ["developer"], "resposta ao PRD-001 (T1)", prd="PRD-001")
    dados = retrato.lista_regras()
    assert dados["propostas"][0]["id"] == p.id and dados["propostas"][0]["proj"] == "app"
    assert any(i["tipo"] == "regra" for i in retrato.retrato()["inbox"])
    regras.aprovar(projeto, p.id)
    dados = retrato.lista_regras()
    assert dados["propostas"] == [] and dados["ativas"][0]["sessoes"] == 0
    mem = retrato.lista_memoria("app")
    assert [x["id"] for x in mem["paginas"]] == ["arquitetura", "decisoes", "comandos", "armadilhas"]
    comandos = next(x for x in mem["paginas"] if x["id"] == "comandos")
    assert comandos["linhas"] >= 1 and comandos["gatilho"] == "todas as sessões" and comandos["caminho"].endswith("comandos.md")


def test_logs_da_sessao_e_ler_desde(projeto):
    _rodar_com_log(Roteiro())
    evs = retrato.eventos()
    sid = next(e["sessao"] for e in evs if e.get("tipo") == "sessao_inicio" and e["papel"] == "developer")
    linhas = retrato.logs_da_sessao(sid)
    tipos = [l["tipo"] for l in linhas]
    assert tipos[0] == "sessao_inicio" and "sessao_fim" in tipos and tipos[-1] in ("sessao_fim", "verificacao", "veredito")
    nome, pos, novos = eventos.ler_desde(None, 0)
    assert novos and pos > 0
    assert eventos.ler_desde(nome, pos)[2] == []
    assert eventos.ler_desde("../../segredo.txt", 0)[2] == []


def test_espera_fecha_quando_voce_responde(projeto):
    _rodar_com_log(Bloqueia())
    CliRunner().invoke(app, ["responder", "PRD-001", "--acao", "pular"])
    p = _prd(retrato.retrato(), "app/PRD-001")
    espera = next(s for s in p["spans"] if s["res"] == "espera")
    assert espera["fim"] is not None and p["status"] == "fila"


def test_provedores_vem_do_config_e_nao_de_nome_fixo(projeto):
    cfg = projeto / ".jig" / "config.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8")
                   + '\n[harness.opencode]\nprovider = "openrouter"\nmodelo = "qualquer/modelo"\n', encoding="utf-8")
    dados = retrato.retrato()
    assert "OpenRouter" in dados["harnesses"]["opencode"]
    assert dados["harnesses"]["claude-code"] == ["Anthropic"]
    eq = dados["projetos"][0]["equipe"]["developer"]
    assert eq["provedor"] == retrato.nome_provedor(eq["provider"])
    assert retrato.nome_provedor("meu-gateway") == "meu-gateway"


def test_sessao_reprovada_leva_o_motivo_e_os_logs_trazem_a_fala(projeto):
    from jig import eventos
    reg = eventos.Registro(mostrar=None)
    base = {"projeto": retrato.retrato()["projetos"][0]["nome"], "prd": "PRD-001"}
    reg("sessão", papel="developer", tipo="sessao_inicio", sessao="sx", harness="opencode", tarefa="T1", **base)
    reg("Vou começar pelo teste.", papel="developer", tipo="fala", sessao="sx", quieto=True, **base)
    reg("veredito: reprovado (T1): sem teste", papel="auditor", tipo="veredito", resultado="reprovado",
        motivo="sem teste", sessao="sx", **base)
    span = next(s for spans in retrato.sessoes(retrato.eventos()).values() for s in spans if s["id"] == "sx")
    assert span["res"] == "falhou" and span["motivo"] == "sem teste"
    logs = [l for l in retrato.logs_da_sessao("sx") if l["tipo"] != "sessao_inicio"]
    assert [l["tipo"] for l in logs] == ["fala", "veredito"]
    assert logs[1]["papel"] == "auditor" and logs[1]["motivo"] == "sem teste"
