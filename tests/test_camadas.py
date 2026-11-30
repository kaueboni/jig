"""Prompts em camadas e o id do projeto em ~/.jig/projetos/<projeto>/."""

import subprocess

from jig import caminhos, camadas

from test_eventos import _rodar_eventos
from test_executor import Roteiro, projeto  # noqa: F401


def test_id_do_remote():
    assert caminhos.id_do_remote("https://github.com/voce/loja.git") == "github.com-voce-loja"
    assert caminhos.id_do_remote("git@github.com:voce/loja.git") == "github.com-voce-loja"
    assert caminhos.id_do_remote("ssh://git@gitlab.empresa.com:2222/time/sub/app") == "gitlab.empresa.com-time-sub-app"
    assert caminhos.id_do_remote("https://user:tok@github.com/Voce/Loja/") == "github.com-Voce-Loja"
    assert caminhos.id_do_remote("") is None and caminhos.id_do_remote("pasta-local") is None


def test_id_do_projeto_usa_origin_ou_a_pasta(tmp_path):
    raiz = tmp_path / "minha-app"
    raiz.mkdir()
    subprocess.run(["git", "-C", str(raiz), "init", "-q"], check=True)
    assert caminhos.id_projeto(raiz) == "minha-app"
    outro = tmp_path / "clone"
    outro.mkdir()
    subprocess.run(["git", "-C", str(outro), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(outro), "remote", "add", "origin", "git@github.com:voce/loja.git"], check=True)
    assert caminhos.id_projeto(outro) == "github.com-voce-loja"


def test_camadas_na_ordem_e_arquivos_ausentes_ignorados(tmp_path, monkeypatch):
    monkeypatch.setenv("JIG_HOME", str(tmp_path / "home"))
    raiz = tmp_path / "app"
    raiz.mkdir()
    lista, final = camadas.montar("developer", raiz, "Implemente a T1.")
    assert [c.chave for c in lista] == ["processo", "globais", "projeto", "regras", "memoria", "tarefa"]
    assert not lista[1].presente and not lista[2].presente
    assert final.startswith("# Você é o developer do Jig")
    assert "## Processo do Jig" in final and "TDD" in final and "RESUMO:" in final
    assert "## Suas instruções" not in final
    # o lembrete do RESUMO fecha o prompt, logo depois da tarefa
    assert final.rstrip().endswith(camadas.LEMBRETE_RESUMO) and final.index("Implemente a T1.") < final.index(camadas.LEMBRETE_RESUMO)

    caminhos.instrucoes_globais("developer").parent.mkdir(parents=True)
    caminhos.instrucoes_globais("developer").write_text("Prefira funções puras.", encoding="utf-8")
    caminhos.instrucoes_projeto(raiz, "developer").parent.mkdir(parents=True)
    caminhos.instrucoes_projeto(raiz, "developer").write_text("Use centavos (int).", encoding="utf-8")
    regras = [{"id": "R4", "texto": "Segredos vêm de config.py."}]
    lista, final = camadas.montar("developer", raiz, "T1", regras, memoria="Decisões: só pagos.")
    ordem = [final.index(x) for x in ("Processo do Jig", "Prefira funções puras.", "Use centavos (int).", "[R4] Segredos", "Decisões: só pagos.", "## Tarefa")]
    assert ordem == sorted(ordem)
    assert "cite o id" in final
    assert lista[2].origem.endswith("agentes/developer.md") and "projetos" in lista[2].origem


def test_processo_fixo_de_cada_papel():
    assert "VEREDITO: APROVADO ou VEREDITO: REPROVADO" in camadas.texto_processo("auditor")
    adv = camadas.texto_processo("advisor")
    assert "BLOQUEIO:" in adv and "PERGUNTA:" in adv and "SUGESTAO:" in adv
    assert "- [ ] T1: título curto" in camadas.texto_processo("tech-lead")
    assert "Revise" not in adv  # o roteiro falso dos testes distingue a revisão por essa palavra


def test_executor_envia_o_prompt_em_camadas(projeto):
    caminhos.instrucoes_globais("auditor").parent.mkdir(parents=True, exist_ok=True)
    caminhos.instrucoes_globais("auditor").write_text("Seja rigoroso com nomes.", encoding="utf-8")
    roteiro = Roteiro()
    _rodar_eventos(roteiro)
    aud = next(p for p in roteiro.pedidos if p.papel == "auditor")
    assert aud.prompt.startswith("# Você é o auditor do Jig")
    assert "Seja rigoroso com nomes." in aud.prompt and "## Tarefa" in aud.prompt and "Audite a tarefa T1" in aud.prompt
    dev = next(p for p in roteiro.pedidos if p.papel == "developer")
    assert "Seja rigoroso" not in dev.prompt
