"""Ordem da fila: (ordem ou infinito, prioridade, id)."""

from jig import executor, prd

from test_executor import projeto  # noqa: F401
from test_prd import PRONTO


def _novo(raiz, id_, prioridade=3, ordem=None):
    texto = PRONTO.replace("status: rascunho", "status: pronto").replace("id: PRD-001", f"id: {id_}")
    texto = texto.replace("prioridade: 2", f"prioridade: {prioridade}")
    caminho = raiz / ".jig" / "backlog" / f"{id_}-x.md"
    caminho.write_text(texto, encoding="utf-8")
    if ordem is not None:
        prd.mudar_campo(caminho, "ordem", ordem)
    return caminho


def _ids(raiz):
    return [prd.ler(c).id for c in executor.fila(raiz)]


def test_sem_ordem_vale_prioridade_e_id(projeto):
    _novo(projeto, "PRD-002", prioridade=1)
    _novo(projeto, "PRD-003", prioridade=3)
    assert _ids(projeto)[0] == "PRD-002"
    assert _ids(projeto).index("PRD-001") < _ids(projeto).index("PRD-003")


def test_ordem_vem_antes_da_prioridade(projeto):
    _novo(projeto, "PRD-002", prioridade=1)
    _novo(projeto, "PRD-003", prioridade=5, ordem=1)
    _novo(projeto, "PRD-004", prioridade=5, ordem=-2)
    assert _ids(projeto)[:2] == ["PRD-004", "PRD-003"]


def test_reordenar_grava_a_ordem(projeto):
    _novo(projeto, "PRD-002")
    _novo(projeto, "PRD-003")
    executor.reordenar(projeto, ["PRD-003", "PRD-001", "PRD-002"])
    assert _ids(projeto) == ["PRD-003", "PRD-001", "PRD-002"]
    assert prd.ler(projeto / ".jig/backlog/PRD-003-x.md").meta["ordem"] == 1


def test_mudar_campo_cria_troca_e_remove(projeto):
    c = _novo(projeto, "PRD-002")
    prd.mudar_campo(c, "ordem", 4)
    prd.mudar_campo(c, "ordem", 2)
    assert prd.ler(c).meta["ordem"] == 2 and c.read_text(encoding="utf-8").count("ordem:") == 1
    prd.mudar_campo(c, "ordem", None)
    assert "ordem" not in prd.ler(c).meta and not prd.checar(prd.ler(c)).erros


def test_turno_avisa_quando_tudo_espera_merge(projeto, monkeypatch):
    """Todos os prontos dependem de PRs sem merge: o turno diz quem espera o quê, em vez de 'fila vazia'."""
    import anyio

    from jig import eventos, notificacao, retrato
    from test_executor import Roteiro

    caminho = projeto / ".jig" / "backlog" / "PRD-001-carrinho.md"
    prd.mudar_status(caminho, "pr-aberto")
    for id_ in ("PRD-002", "PRD-003"):
        c = _novo(projeto, id_)
        c.write_text(c.read_text(encoding="utf-8").replace("depende_de: []", "depende_de: [PRD-001]"), encoding="utf-8")
    monkeypatch.setattr(executor.gitops, "pr_mergeado", lambda raiz, branch: False)
    avisos = []
    monkeypatch.setattr(notificacao, "avisar", lambda titulo, texto, **kw: avisos.append((titulo, texto)))
    reg = eventos.Registro(mostrar=None)
    resumo = anyio.run(lambda: executor.rodar_turno(Roteiro(), reg, sem_pr=True))

    assert [b["prd"] for b in resumo["bloqueados"]] == ["app/PRD-002", "app/PRD-003"]
    evs = retrato.eventos()
    aviso = next(e for e in evs if e.get("tipo") == "fila_bloqueada")
    assert "PRD-002 e PRD-003 esperam o merge do PR de PRD-001" in aviso["texto"]
    fim = next(e for e in reversed(evs) if e.get("tipo") == "turno_fim")
    assert fim["motivo"] == "esperando merge" and len(fim["bloqueados"]) == 2
    assert avisos == [("Nada para rodar", "PRD-002 e PRD-003 esperam o merge do PR de PRD-001.")]
    # o painel marca os PRDs na fila e mostra o item na Inbox
    dados = retrato.retrato()
    p2 = next(p for p in dados["prds"] if p["key"] == "app/PRD-002")
    assert p2["bloqueio"] == "esperando o merge do PR de PRD-001" and p2["bloqueio_dep"] == "PRD-001"
    item = next(i for i in dados["inbox"] if i["tipo"] == "fim")
    assert item["motivo"] == "esperando merge" and len(item["bloqueados"]) == 2


def test_resumo_bloqueados_agrupa_por_dependencia():
    b = [{"prd": "a/PRD-006", "dep": "PRD-005", "motivo": "x"}, {"prd": "a/PRD-007", "dep": "PRD-005", "motivo": "x"},
         {"prd": "a/PRD-008", "dep": "PRD-004", "motivo": "x"}, {"prd": "a/PRD-010", "dep": "", "motivo": "depende de PRD-099, que não está no backlog"}]
    assert executor.resumo_bloqueados(b) == ("PRD-006 e PRD-007 esperam o merge do PR de PRD-005; PRD-008 espera o merge do PR de PRD-004; "
                                             "PRD-010 (depende de PRD-099, que não está no backlog)")
