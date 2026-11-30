"""Skills por papel: a seção [skills] do config decide quais cada papel usa."""

import anyio

from jig import camadas, guarda, skills
from jig.runtime import opencode
from jig.runtime.base import Pedido

from test_executor import Roteiro, _rodar, projeto  # noqa: F401


def _com_skills(raiz, *nomes):
    for n in nomes:
        pasta = raiz / ".claude" / "skills" / n
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / "SKILL.md").write_text(f"---\nname: {n}\ndescription: x\n---\ncorpo\n", encoding="utf-8")


def test_config_por_papel():
    cfg = {"skills": {"tech_lead": ["arquitetura"], "advisor": [], "developer": ["*"], "auditor": "/revisao"}}
    assert skills.do_config(cfg, "tech-lead") == ["arquitetura"]
    assert skills.do_config(cfg, "advisor") == []
    assert skills.do_config(cfg, "developer") is None  # "*" = todas
    assert skills.do_config(cfg, "auditor") == ["revisao"]
    assert skills.do_config({}, "developer") is None  # sem a seção: como antes
    assert skills.do_config({"skills": {"advisor": []}}, "developer") is None  # papel fora da seção


def test_permitidas_so_as_que_existem_e_desconhecidas(tmp_path):
    _com_skills(tmp_path, "arquitetura", "revisao")
    cfg = {"skills": {"tech_lead": ["arquitetura", "arquitetrua"], "auditor": []}}
    assert skills.permitidas(cfg, "tech-lead", tmp_path) == ["arquitetura"]
    assert skills.permitidas(cfg, "auditor", tmp_path) == []
    assert skills.permitidas(cfg, "developer", tmp_path) is None
    assert skills.desconhecidas(cfg, tmp_path) == {"tech_lead": ["arquitetrua"]}


def test_hook_do_claude_recusa_skill_fora_da_lista(tmp_path):
    assert guarda.avaliar_skill("Skill", {"skill": "revisao"}, None) is None
    assert guarda.avaliar_skill("Skill", {"skill": "revisao"}, ["revisao"]) is None
    assert "não está liberada" in guarda.avaliar_skill("Skill", {"skill": "gerar-codigo"}, ["revisao"])
    assert guarda.avaliar_skill("Read", {"file_path": "x"}, []) is None
    bloqueios = []
    cb = guarda.hook(tmp_path, ao_bloquear=lambda f, m: bloqueios.append(m), skills=["revisao"])
    saida = anyio.run(cb, {"hook_event_name": "PreToolUse", "tool_name": "Skill", "tool_input": {"skill": "outra"}}, "t1", None)
    assert saida["hookSpecificOutput"]["permissionDecision"] == "deny" and bloqueios


def test_opencode_libera_so_as_do_papel(tmp_path):
    _com_skills(tmp_path, "arquitetura", "revisao")
    assert opencode.skills_do_pedido(Pedido("auditor", "p", tmp_path)) == ["arquitetura", "revisao"]
    assert opencode.skills_do_pedido(Pedido("auditor", "p", tmp_path, skills=["revisao"])) == ["revisao"]
    assert opencode.skills_do_pedido(Pedido("auditor", "p", tmp_path, skills=[])) == []


def test_prompt_diz_quais_skills_o_papel_usa(tmp_path):
    assert "Skills liberadas para você: revisao" in camadas.montar("auditor", tmp_path, "t", skills=["revisao"])[1]
    assert "Não use skills" in camadas.montar("advisor", tmp_path, "t", skills=[])[1]
    assert "Skills liberadas" not in camadas.montar("developer", tmp_path, "t")[1]


def test_turno_passa_as_skills_do_papel_para_cada_sessao(projeto):
    _com_skills(projeto, "arquitetura", "revisao")
    cfg = projeto / ".jig" / "config.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8") + '\n[skills]\nauditor = ["revisao"]\nadvisor = []\n', encoding="utf-8")
    roteiro = Roteiro()
    _rodar(roteiro)
    por_papel = {p.papel: p for p in roteiro.pedidos}
    assert por_papel["auditor"].skills == ["revisao"] and "Skills liberadas para você: revisao" in por_papel["auditor"].prompt
    assert por_papel["advisor"].skills == [] and "Não use skills" in por_papel["advisor"].prompt
    assert por_papel["developer"].skills is None
