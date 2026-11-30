"""Memória: checkpoints, bloco RESUMO, páginas e o resumo do início da sessão."""

import json
import sys

from typer.testing import CliRunner

from jig import memoria
from jig.cli import app
from jig.estado import EstadoPrd
from jig.runtime.base import Resposta

from test_eventos import _rodar_eventos, _tipo
from test_executor import TESTE_OK, Roteiro, projeto  # noqa: F401
from test_hitl import Bloqueia

# falha enquanto existir falha.txt, imprimindo um erro parecido com o de um teste de verdade
TESTE_COND = (
    f'"{sys.executable}" -c "import pathlib,sys; '
    "f=pathlib.Path('falha.txt'); print('E   KeyError: PIX_SECRET') if f.exists() else None; sys.exit(1 if f.exists() else 0)\""
)


def _usar_teste(projeto, comando):
    cfg = projeto / ".jig" / "config.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8").replace(repr(TESTE_OK), json.dumps(comando)), encoding="utf-8")


def test_extrair_resumo():
    texto = "pronto.\n\nRESUMO:\nFEITO: criei `app/x.py`\n  e o teste\nTENTADO: nada\nPROXIMO: T2\nAPRENDI: segredos em `agent/config.py`\n"
    assert memoria.extrair_resumo(texto) == {"feito": "criei `app/x.py` e o teste", "tentado": "nada",
                                             "proximo": "T2", "aprendi": "segredos em `agent/config.py`"}
    assert memoria.extrair_resumo("**RESUMO:**\n- **FEITO:** x\n- **PRÓXIMO:** y")["proximo"] == "y"
    assert memoria.extrair_resumo("sem bloco") is None


def test_acrescentar_deduplica_e_guarda_a_origem(tmp_path, monkeypatch):
    monkeypatch.setenv("JIG_HOME", str(tmp_path / "home"))
    raiz = tmp_path / "app"
    raiz.mkdir()
    assert memoria.acrescentar(raiz, "decisoes", "Só pedidos pagos.", "sua resposta, PRD-002 spec")
    assert not memoria.acrescentar(raiz, "decisoes", "só  pedidos pagos.", "sua resposta, PRD-009 T1")
    texto = memoria.arquivo_pagina(raiz, "decisoes").read_text(encoding="utf-8")
    assert texto.startswith("# Decisões") and texto.count("Só pedidos pagos.") == 1
    assert "(sua resposta, PRD-002 spec)" in texto


def test_resumo_respeita_o_teto_e_filtra_por_arquivo(tmp_path, monkeypatch):
    monkeypatch.setenv("JIG_HOME", str(tmp_path / "home"))
    raiz = tmp_path / "app"
    raiz.mkdir()
    for i in range(200):
        memoria.acrescentar(raiz, "decisoes", f"decisão número {i} com um texto razoavelmente comprido para ocupar espaço", f"PRD-{i:03d}")
    memoria.acrescentar(raiz, "armadilhas", "`agent/pix.py`: KeyError → ler de config", "PRD-003 T3")
    memoria.acrescentar(raiz, "armadilhas", "`web/app.ts`: tipo errado → corrigir", "PRD-004 T1")
    r = memoria.resumo(raiz, "developer", arquivos=["agent/pix.py"], teto=400)
    assert r.tokens <= 400 and "decisão número 199" in r.texto and "decisão número 0 " not in r.texto
    assert "agent/pix.py" in r.texto and "web/app.ts" not in r.texto
    assert r.paginas == ["decisoes", "armadilhas"]
    assert r.descricao()[0].startswith("memória do projeto: Decisões, Armadilhas (")


def test_rodada_que_falha_e_passa_vira_armadilha_e_chega_na_proxima_sessao(projeto):
    _usar_teste(projeto, TESTE_COND)

    class FalhaUmaVez(Roteiro):
        async def __call__(self, pedido, quota):
            if pedido.papel == "tech-lead":
                docs = pedido.cwd / "docs" / "jig" / "PRD-001"
                (docs / "spec.md").write_text("spec\n", encoding="utf-8")
                (docs / "plano.md").write_text(
                    "- [ ] T1: webhook\n  mexe em `app/pix.py`\n- [ ] T2: reembolso\n  também em `app/pix.py`\n", encoding="utf-8")
                self.chamadas.append("tech-lead")
                self.pedidos.append(pedido)
                return Resposta("feito\nRESUMO:\nFEITO: spec\nAPRENDI: o webhook do PIX fica em `app/pix.py`", session_id="s-tl")
            if pedido.papel == "developer":
                self.chamadas.append("developer")
                self.pedidos.append(pedido)
                n = self.chamadas.count("developer")
                (pedido.cwd / "app").mkdir(exist_ok=True)
                (pedido.cwd / "app" / "pix.py").write_text(f"x = {n}\n", encoding="utf-8")
                if pedido.observar:
                    pedido.observar({"ferramenta": "Edit", "alvo": "app/pix.py", "ok": True})
                if n == 1:
                    (pedido.cwd / "falha.txt").write_text("x", encoding="utf-8")
                else:
                    (pedido.cwd / "falha.txt").unlink(missing_ok=True)
                feito = "li o segredo de config.py" if n == 2 else "implementei"
                return Resposta(f"ok\nRESUMO:\nFEITO: {feito}\nTENTADO: nada\nPROXIMO: -", session_id="s-dev")
            return await super().__call__(pedido, quota)

    roteiro = FalhaUmaVez()
    _, eventos = _rodar_eventos(roteiro)
    armadilhas = memoria.arquivo_pagina(projeto, "armadilhas").read_text(encoding="utf-8")
    assert "`app/pix.py`" in armadilhas and "KeyError: PIX_SECRET" in armadilhas
    assert "→ li o segredo de config.py (PRD-001 T1)" in armadilhas
    devs = [p for p in roteiro.pedidos if p.papel == "developer"]
    assert "PIX_SECRET → li o segredo" not in devs[0].prompt
    assert "PIX_SECRET → li o segredo" in devs[-1].prompt.split("## Tarefa")[0]  # T2 toca app/pix.py
    assert "Armadilhas" in [e for e in _tipo(eventos, "memoria") if e["sessao"] == _tipo(eventos, "sessao_inicio")[-2]["sessao"]][0]["texto"]
    # APRENDI do tech-lead foi para arquitetura.md; comandos do config para comandos.md
    assert "o webhook do PIX fica em `app/pix.py`" in memoria.arquivo_pagina(projeto, "arquitetura").read_text(encoding="utf-8")
    assert "testes (.)" in memoria.arquivo_pagina(projeto, "comandos").read_text(encoding="utf-8")
    # checkpoints gravados durante a sessão; RESUMOs e falhas no estado
    cps = memoria.checkpoints(projeto, "PRD-001")
    assert any(c.get("alvo") == "app/pix.py" for c in cps) and any(c["tipo"] == "verificacao" and not c["ok"] for c in cps)
    estado = EstadoPrd.carregar(projeto, "PRD-001")
    assert estado.falhas[0]["tarefa"] == "T1" and "KeyError" in estado.falhas[0]["erro"]
    assert [r["feito"] for r in estado.resumos if r["papel"] == "developer"][:2] == ["implementei", "li o segredo de config.py"]


def test_resposta_vira_decisao_e_entra_nas_sessoes(projeto):
    _rodar_eventos(Bloqueia())
    assert CliRunner().invoke(app, ["responder", "PRD-001", "Use a fixture env_teste", "--sem-regra"]).exit_code == 0
    decisoes = memoria.arquivo_pagina(projeto, "decisoes").read_text(encoding="utf-8")
    assert "Como testar sem o segredo? → Use a fixture env_teste" in decisoes and "sua resposta, PRD-001 T1" in decisoes
    roteiro = Roteiro()
    _rodar_eventos(roteiro)
    aud = next(p for p in roteiro.pedidos if p.papel == "auditor")
    assert "## Memória" in aud.prompt and "Use a fixture env_teste" in aud.prompt.split("## Tarefa")[0]


def test_armadilhas_repetidas(tmp_path, monkeypatch):
    monkeypatch.setenv("JIG_HOME", str(tmp_path / "home"))
    raiz = tmp_path / "app"
    raiz.mkdir()
    memoria.anotar_armadilha(raiz, ["agent/pix.py"], "KeyError", "config", "PRD-003", "T3")
    assert memoria.armadilhas_repetidas(raiz) == {}
    memoria.anotar_armadilha(raiz, ["agent/pix.py", "x.py"], "Timeout", "relógio falso", "PRD-005", "T1")
    assert memoria.armadilhas_repetidas(raiz) == {"agent/pix.py": ["PRD-003", "PRD-005"]}


def test_arquivos_da_tarefa():
    plano = "- [ ] T1: a\n  mexe em `app/a.py` e web/b.ts\n- [ ] T2: b\n  `c.py`\n"
    assert memoria.arquivos_da_tarefa(plano, "T1") == ["app/a.py", "web/b.ts"]
    assert memoria.arquivos_da_tarefa(plano, "T2") == ["c.py"]


def test_extrair_resumo_aceita_variacoes_que_os_modelos_escrevem():
    assert memoria.extrair_resumo("## RESUMO\n**Feito:** parser da Adq A\n**Próximo passo:** Adq B")["proximo"] == "Adq B"
    r = memoria.extrair_resumo("### Resumo da sessão:\n- FEITO: x\n- TENTADO: y\n- APRENDIZADOS: centavos em int")
    assert r["feito"] == "x" and r["tentado"] == "y" and r["aprendi"] == "centavos em int"
    assert memoria.extrair_resumo("RESUMO:\nFEITO: a\n\nMOTIVO: z\nVEREDITO: APROVADO")["feito"] == "a"


def test_resumo_no_meio_da_sessao_e_achado(tmp_path):
    from jig.runtime.base import Feed, Resposta
    feed = Feed(lambda t, **d: None, "PRD-001", "developer")
    feed.fala("Comecei pelo teste.")
    feed.fala("RESUMO:\nFEITO: T1 pronta\nTENTADO: nada\nPROXIMO: T2")
    feed.fala("Rodei os testes de novo, tudo verde.")
    r = Resposta(texto="Rodei os testes de novo, tudo verde.", texto_sessao="\n\n".join(feed.falas))
    assert memoria.extrair_resumo(r.texto) is None
    assert memoria.extrair_resumo(r.texto_sessao)["feito"] == "T1 pronta"
