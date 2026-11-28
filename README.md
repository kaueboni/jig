# Jig

Na engenharia e na marcenaria, um jig (gabarito) firma a peça e guia a ferramenta para garantir resultados precisos e repetíveis.

O Jig é um orquestrador em Python que coloca agentes autônomos de código nos trilhos, combinando handoffs determinísticos, gates rígidos de qualidade e execução multi-harness. Você coloca os PRDs na fila, deixa uma equipe estruturada de agentes planejar, implementar e auditar o trabalho, e só entra quando uma decisão realmente precisa de você — ou quando o Pull Request final estiver pronto para o seu merge.

Harnesses: Claude Code (Claude Agent SDK) e OpenCode, por papel ou como fallback.

> Estado: em construção. Já dá para rodar: `jig run` leva PRDs prontos até um PR em rascunho. O painel no navegador, as regras aprendidas, a memória compartilhada e a troca de harness estão sendo implementados (veja [Para onde vai](#para-onde-vai)).

## Origem

O Jig nasce da Firma (`kaueboni/firma`): mesmo motor e histórico, novo nome, novo painel e três capacidades novas. Os dados da Firma não são migrados. Se quiser aproveitar algo, copie à mão:

- `~/.firma/projetos.json` → `~/.jig/projetos.json` (troque `.firma` por `.jig` nos caminhos, se houver);
- em cada projeto, `.firma/config.toml` e `.firma/backlog/` → `.jig/` (rode `jig init` antes; ele cria a pasta e o `.gitignore`);
- PRDs em execução não continuam: a branch passa a ser `jig/PRD-x` e os docs ficam em `docs/jig/<PRD>`.

## Instalação (sem PyPI)

O nome de distribuição é `jig-agents` (o `jig` está ocupado no PyPI); o comando continua `jig`.

```bash
# desenvolvendo: instala a pasta em modo editável
git clone https://github.com/kaueboni/jig.git ~/code/jig
cd ~/code/jig
uv tool install --editable .

# em outra máquina, direto do GitHub
uv tool install "git+https://github.com/kaueboni/jig"
```

No Windows (PowerShell), os mesmos comandos funcionam; use `$HOME\code\jig` como pasta. Se `jig` não for reconhecido depois de instalar, rode `uv tool update-shell` e abra um terminal novo.

Pré-requisitos: Python 3.10+, git, GitHub CLI (`gh auth login`), o Claude Code logado com a sua assinatura e o OpenCode 1.19+ com o Gemini conectado:

```bash
npm install -g opencode-ai
opencode auth login      # escolha Google e cole a chave do AI Studio (fica no OpenCode, nunca no Jig)
jig doctor --opencode  # confere que o Gemini responde
```

## Comandos

```bash
jig --version
jig doctor            # confere Python, git, gh, SDK, credencial e OpenCode
jig doctor --quota    # faz uma chamada mínima e mostra o que o SDK informa sobre a quota
jig doctor --opencode # sobe o OpenCode e faz uma chamada mínima em cada modelo não-Claude do projeto
jig init              # dentro de um repositório: detecta, mostra, confirma e cria .jig/
jig projetos          # lista os projetos registrados nesta máquina
jig claude instalar   # instala o /prd no Claude Code (uma vez por máquina)
jig prd novo "Título" --tipo feature   # cria um PRD a partir do modelo (feature, bug, refatoracao)
jig prd listar        # backlog com status
jig prd checar PRD-001   # confere a regra de pronto
jig prd pronto PRD-001   # se passar, põe na fila
```

`jig init` detecta a branch principal, o repositório no GitHub e os comandos de testes e lint (Python, Node, Go, Rust ou Makefile), na raiz e em cada subpasta que seja um projeto (ex.: `agent/`, `web/`). Depois cria `.jig/` com `config.toml`, `backlog/` e `INBOX.md`, acrescenta `.jig/` ao `.gitignore` e registra o projeto em `~/.jig/projetos.json`. Não altera o código, o `CLAUDE.md` nem `.claude/`. Também mostra o que achou de instruções (`CLAUDE.md`, `AGENTS.md`) e skills (`.claude/skills`, `.opencode/skills`). O registro é único por máquina porque a quota é da conta: o Jig divide o mesmo orçamento entre todos os projetos.

`jig doctor` falha se encontrar `ANTHROPIC_API_KEY` no ambiente: com ela, o Claude Code cobra por token em vez de usar a assinatura.

A sonda da quota responde ao primeiro risco técnico: se o SDK informar a utilização da quota em `rate_limit_event`, o orçamento semanal pode ser calculado direto; se não, o Jig estima pelos tokens. A resposta completa fica em `~/.jig/sondas/`.

## PRDs

O PRD é o único ponto em que você decide: o Jig escreve a spec e o advisor aprova. Por isso ele só entra na fila se passar na regra de pronto: tipo, tamanho (P ou M; G precisa ser quebrado), prioridade, todas as seções preenchidas (sem `[PREENCHER]`), critérios de aceite em lista e nenhuma pergunta em aberto. Critérios vagos ("fica melhor") geram aviso.

O jeito mais fácil de escrever um é o `/prd <ideia>` no Claude Code: ele lê o código, pergunta uma coisa por vez e roda `jig prd checar` até passar. Para adiantar pelo celular, veja [docs/prd-pelo-celular.md](docs/prd-pelo-celular.md).

## Rodar

```bash
jig run                       # todos os projetos registrados, até a fila acabar ou um limite parar
jig run -p meu-projeto --max 1   # bom para o primeiro teste
jig assistir                  # em outro terminal: o feed ao vivo
jig status                    # turno, quota da semana e fila de cada projeto
jig parar                     # para depois da sessão atual, sem perder trabalho
```

Para cada PRD pronto, o Jig:

1. cria a worktree `.jig/worktrees/PRD-001` na branch `jig/PRD-001` e liga a ela os `.venv`, `node_modules`, `.claude` e `.opencode` do repositório (sem reinstalar nada; as skills locais chegam aos agentes e nunca entram em commit);
2. o tech-lead escreve `docs/jig/PRD-001/spec.md` e `plano.md`, e o advisor aprova ou pede uma correção; depois da correção o advisor revisa de novo, e uma segunda reprovação estaciona o PRD;
3. commit, push e PR em rascunho, já no início, para acompanhar pelo GitHub;
4. para cada tarefa: o developer implementa com TDD, o próprio Jig roda os testes e o lint do `config.toml`, o auditor revisa; reprovou, volta ao developer (até 3 rodadas, depois uma última com o diagnóstico do advisor); aprovou, commit e push;
5. no fim, o PRD vira `pr-aberto`. Se algo só a pessoa pode decidir, vira `estacionado` com o motivo em `.jig/INBOX.md`.

Regras em código, para todos os agentes (hook no Claude, plugin no OpenCode): nada de push, commit, troca de branch, `rm -rf`, `gh`, dependência nova, leitura de `.env` ou das credenciais dos agentes; escrita só dentro da worktree e nunca em `.git`, `.claude` ou `.opencode`. O tech-lead só escreve em `docs/jig/<PRD>/`; o advisor e o auditor só leem (o que mexerem é desfeito); o developer não mexe na spec.

Quota e fallback: quando o Claude fica sem quota (ou passa do `teto_semanal`), cada papel com `fallback_*` passa para o Gemini pelo resto do turno, recebendo a worktree como está e um handoff do Jig (`.jig/estado/<PRD>-handoff.md`). Sem fallback, o Jig pausa e o PRD volta para a fila. Erros de credencial, rede ou modelo inexistente nunca acionam fallback: o PRD estaciona com a causa. O Jig também para fora da `janela` ou com `jig parar`, e retoma exatamente da rodada em que parou.

Ajustes opcionais no `.jig/config.toml`:

```toml
[execucao]
permissao = "bypassPermissions"   # sessões do Claude; as regras do Jig valem em qualquer modo
rodadas = 3

# Um bloco por papel: tech_lead, advisor, developer, auditor.
# provider: anthropic (assinatura Claude) ou google (Gemini via OpenCode). Nunca ponha chaves aqui.
[modelos.developer]
provider = "anthropic"
model = ""                        # vazio = o padrão do Claude Code
fallback_provider = "google"
fallback_model = "gemini-3.8-flash"
```

O formato antigo (`[modelos]` com `trabalho` e `advisor`) continua funcionando: vira Claude com fallback para o Gemini.

Avisos no desktop: o Jig mostra uma notificação do sistema quando um PR fica pronto, quando um PRD estaciona (clicar abre o INBOX), quando um provedor fica sem quota e no fim do turno. Não precisa de dependência nem de admin: no Windows usa o PowerShell, no macOS o `terminal-notifier` (se instalado) ou o `osascript`, no Linux o `notify-send`. Teste com `jig notificar`. Para escolher os eventos ou desligar:

```toml
[notificacao]
desktop = true
eventos = ["pr", "estacionado", "quota", "fim"]
persistente = ["pr", "estacionado"]   # ficam na tela até o clique; true/false vale para todos
```

No Windows, os persistentes viram lembretes com os botões Abrir e Dispensar. No macOS, para ficarem na tela, mude o estilo das notificações do app do terminal para "Alertas" em Ajustes > Notificações. `JIG_NOTIFICAR=0` no ambiente desliga tudo.

Skills do projeto: prefira `.claude/skills/`, que o Claude e o OpenCode leem (`.opencode/skills/` só vale para os papéis no Gemini). Elas não precisam estar no git. Os agentes só enxergam as skills do projeto, nunca as globais da sua máquina.

## Desenvolvimento

```bash
uv sync
uv run pytest
```

## Para onde vai

Em implementação, nesta ordem:

- **Painel** (`jig painel`): a interface principal, no navegador, só em `127.0.0.1`. Inbox com as pendências de todos os projetos, fila, rascunhos, cascata de execução de cada PRD na cor do harness (laranja Claude Code, azul OpenCode), tokens por harness · modelo (nunca somando modelos diferentes), agentes e regras.
- **Regras aprendidas**: depois de cada resposta sua, o Jig propõe uma regra geral; ela só vale com a sua aprovação. Ficam em `~/.jig/regras.md` e `~/.jig/projetos/<projeto>/regras.md`.
- **Memória compartilhada**: checkpoints, handoffs tipados e páginas do projeto (Arquitetura, Decisões, Comandos, Armadilhas) em `~/.jig/projetos/<projeto>/memoria/`, montados sem chamada extra de modelo. Cada sessão começa com um resumo curto do que importa para a tarefa.
- **Troca de harness**: automática quando um harness falha (sobrecarga, 429, queda) e manual com `jig trocar PRD-003 --para opencode`, sempre com um handoff entregue uma única vez.

Tudo que é seu e não do repositório mora em `~/.jig/projetos/<projeto>/`, onde `<projeto>` vem do remote `origin` (ex.: `github.com-voce-loja`).
