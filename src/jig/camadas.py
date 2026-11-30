"""O prompt de cada sessão, em camadas, na ordem:

1. **Processo do Jig** (fixo, aqui no código): formato do plano, `VEREDITO:`, `BLOQUEIO`,
   `PERGUNTA:`, `RESUMO:`, limites;
2. **Suas instruções** em `~/.jig/agentes/<papel>.md`;
3. **Instruções do projeto** em `~/.jig/projetos/<projeto>/agentes/<papel>.md`;
4. **Regras aprendidas** (aprovadas por você; regras.py);
5. **Memória** (memoria.py);
6. **Tarefa** (o que o executor pede nesta sessão).

Arquivos ausentes são ignorados. `montar` devolve as camadas e o prompt final; o executor envia
exatamente esse texto, e o painel mostra o mesmo com a tarefa trocada por um marcador.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from jig import skills as skillsmod
from jig import caminhos

MARCADOR_TAREFA = "<inserida pelo Jig em cada sessão: PRD, spec, plano, tarefa da vez e retorno>"

SKILLS = (
    "Antes de começar, veja as skills do projeto (ferramenta Skill) e as instruções em CLAUDE.md/AGENTS.md, "
    "se existirem, e siga-as."
)
PERGUNTA_SUGESTAO = (
    "Se reprovar ou bloquear, o dono do projeto vai decidir: antes do fim, escreva uma linha `PERGUNTA:` com a decisão "
    "que só ele pode tomar, numa frase só, e uma linha `SUGESTAO:` com a resposta que você recomenda."
)
RESUMO = """Termine a sessão com este bloco, exatamente com estes rótulos (o Jig guarda e entrega a quem continuar):
RESUMO:
FEITO: o que ficou pronto
TENTADO: o que não funcionou e por quê (ou "nada")
PROXIMO: o próximo passo
APRENDI: fatos duráveis do projeto que valem para as próximas tarefas (opcional)"""
COM_RESUMO = ("developer", "tech-lead")
LEMBRETE_RESUMO = ("Lembrete: a sua última mensagem da sessão termina com o bloco RESUMO: "
                   "(FEITO:, TENTADO:, PROXIMO:, APRENDI:), mesmo que algo tenha dado errado.")
CITAR_REGRAS = "Quando uma regra aprendida influenciar o que você fez, cite o id dela entre colchetes (ex.: [R4])."

PROCESSO: dict[str, list[str]] = {
    "tech-lead": [
        "Você escreve só a spec e o plano do PRD, e só dentro da pasta de docs do PRD indicada na tarefa. Não escreve código nem testes.",
        "O plano usa EXATAMENTE este formato, uma linha por tarefa, seguida de 1 a 3 linhas explicando:\n"
        "- [ ] T1: título curto\n  O que fazer e qual teste prova que ficou pronto.\n- [ ] T2: ...",
        "Cada tarefa é pequena o bastante para um developer fazer e testar sozinho; cada critério de aceite do PRD é coberto por alguma tarefa.",
        RESUMO,
    ],
    "advisor": [
        "Você decide em nome do dono do projeto e só lê: não edita arquivos nem roda comandos (o que mexer é desfeito).",
        "Numa revisão, termine com duas linhas: MOTIVO: o motivo principal, em uma frase; e depois, "
        "exatamente assim: VEREDITO: APROVADO ou VEREDITO: REPROVADO.",
        'Se algo só o dono do projeto pode decidir (mudança irreversível, dependência nova, algo fora do PRD), comece a resposta com "BLOQUEIO:" e explique.',
        PERGUNTA_SUGESTAO,
    ],
    "developer": [
        "Você implementa SOMENTE a tarefa pedida, com TDD: escreva ou ajuste o teste primeiro, veja falhar, implemente, veja passar.",
        "Não faça commit, push nem mude de branch (o Jig faz isso). Não instale dependência nova.",
        "Não mexa em tarefas futuras, na pasta de docs do PRD, em `.claude/` nem em `.opencode/`.",
        RESUMO,
    ],
    "auditor": [
        "Você só lê: não edita arquivos nem roda comandos (o Jig já rodou os testes e o lint; o que mexer é desfeito).",
        "Confira: a tarefa foi feita por inteiro e só ela; há teste que prova o comportamento; nada fora do escopo; "
        'nada que viole os "Limites do advisor" do PRD (por exemplo, dependência nova); código legível e coerente com o resto do projeto.',
        "Se reprovar, liste só os itens críticos ou importantes, cada um com a correção esperada.",
        "Termine com duas linhas: MOTIVO: o motivo principal, em uma frase (se aprovar, o que convenceu); "
        "e depois, exatamente assim: VEREDITO: APROVADO ou VEREDITO: REPROVADO",
    ],
}

NOMES = {
    "processo": "Processo do Jig",
    "globais": "Suas instruções",
    "projeto": "Instruções do projeto",
    "regras": "Regras aprendidas",
    "memoria": "Memória",
    "tarefa": "Tarefa",
}


@dataclass
class Camada:
    chave: str
    nome: str
    texto: str
    origem: str = ""  # arquivo de onde veio (vazio = código ou gerado)
    presente: bool = True

    def como_dict(self) -> dict:
        return {"chave": self.chave, "nome": self.nome, "texto": self.texto, "origem": self.origem, "presente": self.presente}


def texto_processo(papel: str) -> str:
    return "\n".join(f"- {linha}" if "\n" not in linha else linha for linha in PROCESSO.get(papel, [])) + f"\n- {SKILLS}"


def _ler(caminho: Path) -> str:
    try:
        return caminho.read_text(encoding="utf-8-sig").strip()
    except OSError:
        return ""


def camadas(papel: str, raiz: Path, tarefa: str, regras: list[dict] | None = None, memoria: str = "",
            skills: list[str] | None = None) -> list[Camada]:
    glob, proj = caminhos.instrucoes_globais(papel), caminhos.instrucoes_projeto(raiz, papel)
    regras = regras or []
    texto_regras = ""
    if regras:
        texto_regras = "\n".join(f"- [{r['id']}] {r['texto']}" for r in regras) + f"\n\n{CITAR_REGRAS}"
    return [
        Camada("processo", NOMES["processo"], "\n".join(x for x in (texto_processo(papel), skillsmod.para_prompt(skills)) if x)),
        Camada("globais", NOMES["globais"], _ler(glob), str(glob), glob.exists()),
        Camada("projeto", NOMES["projeto"], _ler(proj), str(proj), proj.exists()),
        Camada("regras", NOMES["regras"], texto_regras, presente=bool(regras)),
        Camada("memoria", NOMES["memoria"], memoria.strip(), presente=bool(memoria.strip())),
        Camada("tarefa", NOMES["tarefa"], tarefa.strip()),
    ]


def juntar(papel: str, lista: list[Camada]) -> str:
    """O prompt final: só as camadas com texto, cada uma com o seu título."""
    partes = [f"# Você é o {papel} do Jig"]
    for c in lista:
        if c.texto:
            partes.append(f"## {c.nome}\n\n{c.texto}")
    if papel in COM_RESUMO:
        partes.append(LEMBRETE_RESUMO)
    return "\n\n".join(partes) + "\n"


def montar(papel: str, raiz: Path, tarefa: str, regras: list[dict] | None = None, memoria: str = "",
           skills: list[str] | None = None) -> tuple[list[Camada], str]:
    lista = camadas(papel, raiz, tarefa, regras, memoria, skills)
    return lista, juntar(papel, lista)
