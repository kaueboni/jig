"""Handoff tipado entregue uma vez e troca de harness automática e manual."""

from typer.testing import CliRunner

from jig import executor, handoff, hitl, memoria, troca
from jig.cli import app
from jig.estado import EstadoPrd
from jig.runtime import erros
from jig.runtime.base import Resposta

from test_eventos import _rodar_eventos, _tipo
from test_executor import Roteiro, projeto  # noqa: F401
from test_hitl import Bloqueia


class SobrecargaNoClaude(Roteiro):
    """O Claude Code sobrecarrega (529) na primeira sessão do developer, depois de mexer na worktree."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.caiu = False

    async def __call__(self, pedido, quota):
        if pedido.papel == "developer" and pedido.provider == "anthropic" and not self.caiu:
            self.caiu = True
            self.chamadas.append("developer@claude")
            self.pedidos.append(pedido)
            (pedido.cwd / "meio.py").write_text("x = 1  # pela metade\n", encoding="utf-8")
            if pedido.observar:
                pedido.observar({"ferramenta": "Write", "alvo": "meio.py", "ok": True})
            return Resposta("", erro="529 overloaded (depois de 2 tentativas)", tipo_erro=erros.TRANSITORIO)
        return await super().__call__(pedido, quota)


def test_troca_automatica_por_sobrecarga(projeto, avisos):
    roteiro = SobrecargaNoClaude()
    resumo, eventos = _rodar_eventos(roteiro)
    fins = _tipo(eventos, "sessao_fim")
    caida = next(e for e in fins if e["resultado"] == "erro")
    assert caida["harness"] == "claude-code" and caida["tipo_erro"] == erros.TRANSITORIO and "529" in caida["erro"]
    t = _tipo(eventos, "troca_harness")[0]
    assert (t["papel"], t["de"], t["para"], t["handoff"]) == ("developer", "claude-code", "opencode", "H1")
    assert t["motivo"] == "automático: Claude Code sobrecarregado (529)"
    assert any("trocou de harness" in a[0] for a in avisos)

    devs = [p for p in roteiro.pedidos if p.papel == "developer"]
    assert devs[1].provider == "google" and "Handoff H1" in devs[1].prompt and "meio.py" in devs[1].prompt
    assert all("Handoff H1" not in p.prompt for p in devs[2:])  # nunca injetado de novo
    seguinte = next(e for e in _tipo(eventos, "sessao_inicio") if e["sessao"] == devs[1].sessao)
    assert seguinte["handoff"] == "H1" and seguinte["memoria_tokens"] > 0
    assert any(e["texto"].startswith("recebeu o handoff H1 (") and e["sessao"] == devs[1].sessao for e in _tipo(eventos, "memoria"))
    h = handoff.listar(projeto)[0]
    assert h["status"] == "consumido" and h["entregue"]["sessao"] == devs[1].sessao and h["entregue"]["harness"] == "opencode"
    assert EstadoPrd.carregar(projeto, "PRD-001").feitas == ["T1", "T2"]


def test_conteudo_e_teto_do_handoff(projeto):
    _rodar_eventos(Bloqueia())  # T1 falhou nas rodadas e estacionou com mudanças na worktree
    estado = EstadoPrd.carregar(projeto, "PRD-001")
    estado.resumos.append({"papel": "developer", "tarefa": "T1", "rodada": 3, "feito": "criei mudanca_3.py",
                           "tentado": "ler o .env (bloqueado)", "proximo": "T1 com o segredo de config.py"})
    wt = projeto / ".jig" / "worktrees" / "PRD-001"
    (wt / "novo.py").write_text("y = 2\n", encoding="utf-8")
    h = handoff.criar(projeto, "app", "PRD-001", "developer", "claude-code", "opencode", "manual: teste", estado, wt, "docs/jig/PRD-001")
    assert h["status"] == "aberto" and h["entregue"] is None and h["tarefa"] == "T1"
    assert any("criei mudanca_3.py" in x for x in h["feito"])
    assert any("auditor: falta teste" in x for x in h["falhou"]) and any("ler o .env" in x for x in h["falhou"])
    assert h["proximo"] == "T1 com o segredo de config.py"
    assert "novo.py" in h["arquivos"] and "novo.py" in h["diff_stat"]
    assert 0 < h["tamanho_tokens"] <= handoff.TETO_TOKENS
    assert (memoria.pasta(projeto) / "handoffs" / "H1.json").exists()

    estado.falhas += [{"tarefa": "T1", "rodada": i, "erro": "erro muito comprido " * 30} for i in range(40)]
    grande = handoff.criar(projeto, "app", "PRD-001", "developer", "claude-code", "opencode", "x", estado, wt, "docs/jig/PRD-001", teto=400)
    assert grande["tamanho_tokens"] <= 400 and grande["id"] == "H2"
    assert grande["falhou"][-1].startswith("T1 r") and len(grande["falhou"]) < len(estado.falhas)  # cortou os mais antigos


def test_troca_manual_num_prd_que_nunca_rodou_so_troca(projeto):
    r = CliRunner().invoke(app, ["trocar", "PRD-001", "--para", "opencode"])
    assert r.exit_code == 0 and "sem handoff" in r.output
    estado = EstadoPrd.carregar(projeto, "PRD-001")
    assert estado.harness_override == {"developer": "opencode"} and handoff.listar(projeto) == []
    roteiro = Roteiro()
    _rodar_eventos(roteiro)
    assert {p.provider for p in roteiro.pedidos if p.papel == "developer"} == {"google"}
    assert {p.provider for p in roteiro.pedidos if p.papel == "auditor"} == {"anthropic"}


def test_troca_manual_num_prd_parado_gera_handoff(projeto):
    _rodar_eventos(Bloqueia())
    r = CliRunner().invoke(app, ["trocar", "app/PRD-001", "--para", "opencode", "--papel", "developer"])
    assert r.exit_code == 0 and "Handoff H1" in r.output
    h = handoff.aberto(projeto, "PRD-001", "developer")
    assert h["motivo"] == "manual: você trocou para OpenCode" and h["de"] == "claude-code"
    CliRunner().invoke(app, ["responder", "PRD-001", "--acao", "pular"])
    roteiro = Roteiro()
    _rodar_eventos(roteiro)
    dev = next(p for p in roteiro.pedidos if p.papel == "developer")
    assert dev.provider == "google" and "Handoff H1" in dev.prompt


def test_troca_manual_com_o_prd_rodando_vale_na_proxima_sessao(projeto):
    class TrocaNoMeio(Roteiro):
        async def __call__(self, pedido, quota):
            r = await super().__call__(pedido, quota)
            if pedido.papel == "developer" and self.chamadas.count("developer") == 1:
                local = hitl.localizar("PRD-001")
                assert troca.pedir(local, "developer", "opencode", rodando=True)["situacao"] == "pendente"
            return r

    roteiro = TrocaNoMeio()
    _, eventos = _rodar_eventos(roteiro)
    devs = [p for p in roteiro.pedidos if p.papel == "developer"]
    assert devs[0].provider == "anthropic" and devs[1].provider == "google"  # a sessão em curso não foi interrompida
    assert "Handoff H1" in devs[1].prompt
    t = _tipo(eventos, "troca_harness")[0]
    assert t["motivo"] == "manual: você trocou para OpenCode" and t["handoff"] == "H1"


def test_troca_manual_valida(projeto):
    r = CliRunner().invoke(app, ["trocar", "PRD-001", "--para", "vscode"])
    assert r.exit_code == 1 and "harness inválido" in r.output
    r = CliRunner().invoke(app, ["trocar", "PRD-001", "--para", "claude-code"])
    assert r.exit_code == 0 and "já está no Claude Code" in r.output


def test_harness_sem_modelo_configurado(projeto):
    from test_executor import _sem_fallback

    _sem_fallback(projeto)
    r = CliRunner().invoke(app, ["trocar", "PRD-001", "--para", "opencode"])
    assert r.exit_code == 1 and "[harness.opencode]" in r.output
    cfg = projeto / ".jig" / "config.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8") + '\n[harness.opencode]\nprovider = "databricks"\nmodelo = "databricks-claude-sonnet"\n', encoding="utf-8")
    assert CliRunner().invoke(app, ["trocar", "PRD-001", "--para", "opencode"]).exit_code == 0
    roteiro = Roteiro()
    _rodar_eventos(roteiro)
    dev = next(p for p in roteiro.pedidos if p.papel == "developer")
    assert (dev.provider, dev.modelo) == ("databricks", "databricks-claude-sonnet")


def test_alvos_respeitam_a_troca(projeto):
    from jig import config

    cfg = config.carregar(projeto)
    turno = executor.Turno(projeto, cfg, lambda *a, **k: None, None, None)
    estado = EstadoPrd()
    assert turno._alvos("developer", estado)[0][0] == "anthropic"
    estado.harness_override = {"developer": "opencode"}
    assert turno._alvos("developer", estado) == [("google", "gemini-3.8-flash")]
