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
