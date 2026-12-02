# Jig

Na engenharia e na marcenaria, um jig (gabarito) firma a peça e guia a ferramenta para garantir resultados precisos e repetíveis.

O Jig é um orquestrador em Python que coloca agentes autônomos de código nos trilhos, combinando handoffs determinísticos, gates rígidos de qualidade e execução multi-harness. Você coloca os PRDs na fila, deixa uma equipe estruturada de agentes planejar, implementar e auditar o trabalho, e só entra quando uma decisão realmente precisa de você — ou quando o Pull Request final estiver pronto para o seu merge.

- **Harnesses:** Claude Code (Claude Agent SDK) e OpenCode (por exemplo, com modelos do OpenRouter), por papel e como fallback um do outro.
- **Painel no navegador** (`jig painel`): Inbox com o que pede você, cascata de execução de cada PRD, regras, memória, agentes e tokens. Só nesta máquina.
- **Regras aprendidas:** suas respostas viram regras propostas; só valem com a sua aprovação.
- **Memória compartilhada:** cada sessão começa sabendo o que importa do projeto, e um handoff tipado leva o trabalho de um harness para o outro.
- **Troca de harness no meio da tarefa:** automática quando um harness falha, manual quando você quer.

## Origem

O Jig nasce da Firma (`kaueboni/firma`): mesmo motor e histórico, novo nome, novo painel e três capacidades novas (regras aprendidas, memória compartilhada entre harnesses e troca de harness no meio da tarefa).

Os dados da Firma não são migrados. Para aproveitar algo, copie à mão:

- `~/.firma/projetos.json` → `~/.jig/projetos.json`;
- em cada projeto, rode `jig init` (cria `.jig/` e o `.gitignore`) e copie `.firma/config.toml` e `.firma/backlog/` para `.jig/`;
- PRDs em execução não continuam: a branch agora é `jig/PRD-x` e os docs ficam em `docs/jig/<PRD>`.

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

Pré-requisitos: Python 3.10+, git, GitHub CLI (`gh auth login`), o Claude Code logado na sua conta e, para os papéis no OpenCode, o OpenCode 1.19+ com o provedor conectado:

```bash
npm install -g opencode-ai
opencode auth login      # conecte o provedor (ex.: OpenRouter); a chave fica no OpenCode, nunca no Jig
jig doctor --opencode    # sobe o OpenCode e faz uma chamada mínima em cada modelo não-Claude do projeto
```

## Comandos

```bash
jig doctor               # confere Python, git, gh, SDK, credencial e OpenCode
jig init                 # dentro de um repositório: detecta, mostra, confirma e cria .jig/
jig projetos             # projetos registrados nesta máquina
jig claude instalar      # instala o /prd no Claude Code (uma vez por máquina)

jig prd novo "Título" --tipo feature   # cria um PRD a partir do modelo (feature, bug, refatoracao)
jig prd listar | checar PRD-001 | pronto PRD-001

jig painel               # abre o painel no navegador (http://127.0.0.1:8765)
jig run                  # um turno: todos os projetos registrados, em sequência
jig run -p loja --max 1  # bom para o primeiro teste
jig status | assistir | parar

jig responder PRD-003                      # mostra a pendência e as opções
jig responder PRD-003 "sua orientação"     # responde; o PRD volta para o topo da fila
jig responder loja/PRD-003 --acao pular    # ids se repetem entre projetos: use projeto/PRD
jig trocar PRD-003 --para opencode [--papel developer]
jig regras listar | aprovar R4 [--global] [--papeis developer,auditor] | descartar R4
jig notificar            # testa os avisos do desktop
```

## PRDs

O PRD é o único ponto em que você decide: o Jig escreve a spec e o advisor aprova. Por isso ele só entra na fila se passar na regra de pronto: tipo, tamanho (P ou M; G precisa ser quebrado), prioridade, todas as seções preenchidas (sem `[PREENCHER]`), critérios de aceite em lista e nenhuma pergunta em aberto.

O jeito mais fácil de escrever um é o `/prd <ideia>` no Claude Code: ele lê o código, pergunta uma coisa por vez e roda `jig prd checar` até passar. O painel mostra os rascunhos, o que falta na regra de pronto e o botão "Pôr na fila". Para adiantar pelo celular, veja [docs/prd-pelo-celular.md](docs/prd-pelo-celular.md).

A fila ordena por `ordem` (campo opcional no cabeçalho do PRD; o painel muda com ↑/↓), depois prioridade e id. Responder uma pendência põe o PRD no topo. Um PRD com `depende_de` só roda depois do merge do PR de que ele depende; até lá o turno o pula. Quando todos os prontos estão nessa situação, o turno avisa quem espera o merge de quê (no terminal, na Inbox, numa notificação e em cada PRD da Fila, com o atalho para o PR), em vez de terminar calado.

## O turno

Para cada PRD pronto, o Jig:

1. cria a worktree `.jig/worktrees/PRD-001` na branch `jig/PRD-001` e liga a ela os `.venv`, `node_modules`, `.claude` e `.opencode` do repositório;
2. o tech-lead escreve `docs/jig/PRD-001/spec.md` e `plano.md`, e o advisor aprova ou pede uma correção; uma segunda reprovação estaciona o PRD;
3. commit, push e PR em rascunho, já no início;
4. para cada tarefa: o developer implementa com TDD, o próprio Jig roda os testes e o lint do `config.toml`, o auditor revisa; reprovou, volta ao developer (até 3 rodadas, depois uma última com o diagnóstico do advisor); aprovou, commit e push;
5. no fim, o PRD vira `pr-aberto`. Se algo só você pode decidir, vira `estacionado` com uma pendência na Inbox.

Um turno passa pelos projetos em sequência (nunca em paralelo). Regras em código valem para todos os agentes (hook no Claude Code, plugin no OpenCode): nada de push, commit, troca de branch, `rm -rf`, `gh`, dependência nova, leitura de `.env` ou das credenciais; escrita só dentro da worktree. O tech-lead só escreve em `docs/jig/<PRD>/`; o advisor e o auditor só leem (o que mexerem é desfeito).

### Pendências

Quando um PRD estaciona, a pendência tem tipo (`tarefa-bloqueada`, `spec-reprovada`, `erro`, `sem-github`), a pergunta numa frase, o contexto, o parecer do advisor e as opções, com uma sugerida. O advisor termina a revisão da spec e o diagnóstico com `PERGUNTA:` e `SUGESTAO:`. Responder pelo painel ou com `jig responder` é a mesma coisa: refaz a spec com a sua resposta, aprova a spec como está, recomeça as rodadas com a sua orientação, pula a tarefa ou retoma depois de um erro de ambiente. O `.jig/INBOX.md` continua como registro legível.

## Painel

`jig painel` abre a interface principal. Inbox (pendências, PRs prontos, fim do turno e regras propostas, de todos os projetos), Rodando, Fila, Para revisar, Rascunhos, Regras aprendidas, Memória, Agentes e Tokens; seletor de projeto; paleta ⌘K; atalhos `j`/`k`, `1`–`9`, `r`, `⌘↵`, `Esc`; avisos do navegador; tema claro e escuro; funciona no celular (na mesma máquina).

O detalhe de cada PRD mostra a **cascata de execução**: uma linha por sessão, na cor do harness (laranja Claude Code, azul OpenCode), com duração e tokens; a rodada que falhou e o erro do harness listrados com borda vermelha; a espera por você em âmbar. Clicar numa sessão mostra o log ao vivo. O bloco "Developer neste PRD" mostra o harness e o modelo atuais e troca de harness com um clique.

A página **Tokens** mostra só o que é do Jig: as sessões do `/prd` (especificação) e as que o Jig abre para executar cada PRD (spec, developer, auditor, advisor). Você escolhe o período (7 dias, 30 dias, este mês, tudo ou datas), o projeto e, tocando na lista, um ou vários PRDs; o custo, o gráfico por dia (por semana em períodos longos) e os modelos passam a contar só o que foi marcado. Tokens nunca somam modelos diferentes (cada modelo tem a sua linha, com entrada, cache e saída); o custo, em dólar, soma.

O custo é **estimado pelo preço de API** e vem do [tokscale](https://github.com/junhoyeo/tokscale) (`npm install -g tokscale`), que lê os logs locais do Claude Code e do OpenCode. A ligação é pelo ID da sessão: o Jig grava o ID que o harness devolve (`sessao_harness` no `sessao_fim`) e o `/prd` passa o `${CLAUDE_SESSION_ID}` do Claude Code para `jig prd novo|checar|pronto --sessao`, que o anota em `sessoes_prd` no cabeçalho do PRD. Com assinatura, não é o que você paga: serve para comparar PRDs. O tokscale busca a tabela pública de preços (sem rede, usa o cache dele com `--offline`); os seus dados de uso não saem da máquina. O resultado fica guardado por um minuto, e um modelo sem preço na tabela aparece com "—". Sem ele, a página mostra só os tokens; outro executável: `JIG_TOKSCALE=/caminho/do/tokscale`; o `jig doctor` diz se ele foi encontrado. Só contam as sessões a partir desta versão (as antigas não têm o ID) e, para o `/prd` passar o ID, rode `jig claude instalar --forcar` uma vez.

Segurança local: o servidor só escuta em `127.0.0.1`, recusa `Host` diferente de `localhost:<porta>`/`127.0.0.1:<porta>`, exige um token gerado a cada subida (que vai na página) em toda leitura e ação, não tem CORS e não guarda cache. "Rodar turno" sobe o `jig run` num processo à parte: fechar o painel não para o turno.

## Prompts em camadas

Cada sessão recebe, nesta ordem: o **processo do Jig** (fixo, no código: formato do plano, `VEREDITO:`, `BLOQUEIO`, `PERGUNTA:`, `RESUMO:`, limites) → **suas instruções** em `~/.jig/agentes/<papel>.md` → **instruções do projeto** em `~/.jig/projetos/<projeto>/agentes/<papel>.md` → **regras aprendidas** → **memória** → **tarefa**. Arquivos ausentes são ignorados. A página Agentes mostra as camadas e o prompt final, idêntico ao que o executor envia. O painel só mostra: para mudar, edite os arquivos.

Tudo que é seu e não do repositório mora em `~/.jig/projetos/<projeto>/` (memória, instruções e regras do projeto): sobrevive a `git clean` e a clonar de novo, vale para todos os clones e nunca vai para um commit. O `<projeto>` vem do remote `origin` (`github.com/voce/loja` → `github.com-voce-loja`), com o nome da pasta como reserva.

## Regras aprendidas

Depois de cada resposta sua com orientação, uma sessão curta no modelo do advisor propõe uma regra geral (`REGRA:` e `PAPEIS:`) ou nenhuma. A proposta aparece na Inbox; você edita o texto, o escopo e os papéis e aprova, ou descarta. Aprovada, ela vai para:

```markdown
## R4 · developer, auditor
Leia segredos de app/config.py; nos testes, use a fixture env_teste.
> origem: resposta ao PRD-003 (T3), 28/11/2026
```

em `~/.jig/projetos/<projeto>/regras.md` (ou `~/.jig/regras.md`, para todos os projetos). Editar e desativar é no arquivo ("(desativada)" no título). O agente cita `[R4]` quando a regra influencia o que fez; o painel mostra quantas sessões receberam e quantas paradas a regra evitou (aproximação: sessões que citaram a regra e passaram sem rodada extra nem estacionar). Acima de ~15 regras ativas por papel, o painel sugere consolidar: instruções longas derrubam a aderência dos modelos.

## Memória compartilhada

Sem nenhuma chamada extra de modelo, em `~/.jig/projetos/<projeto>/memoria/`:

- `checkpoints/<PRD>.jsonl`: arquivos lidos e editados, verificações e vereditos, gravados durante a sessão (uma sessão que cai de repente ainda deixa o estado recente);
- o bloco `RESUMO:` (FEITO, TENTADO, PROXIMO, APRENDI) com que o developer e o tech-lead terminam cada sessão;
- páginas em markdown, editáveis à mão: `decisoes.md` (suas respostas), `comandos.md` (do config e das verificações que passaram), `armadilhas.md` ("arquivo: erro → o que resolveu", quando uma rodada falha e a seguinte passa) e `arquitetura.md` (os APRENDI do tech-lead).

Toda sessão começa com um resumo de até ~1.500 tokens: o handoff aberto, se houver; Decisões e Comandos; e as linhas de Arquitetura e Armadilhas que tocam os arquivos da tarefa. Memória é contexto, não regra: quando a mesma armadilha aparece em dois PRDs, o Jig propõe uma regra.

## Troca de harness

- **Automática:** quando uma sessão falha por erro do harness (sobrecarga, 429, 5xx, sem quota, credencial, harness indisponível) depois das novas tentativas, o papel passa para o outro harness configurado até o fim do PRD, com handoff e aviso.
- **Manual:** `jig trocar PRD-003 --para opencode` ou o botão no painel. Se uma sessão daquele papel estiver rodando, a troca vale a partir da próxima; se o PRD nunca rodou, só troca o harness.

O handoff é tipado e entregue uma única vez, na primeira sessão daquele papel naquele PRD: feito, tentado e falhou (com o erro), próximo passo, arquivos tocados, `git diff --stat` (inclusive o que não foi commitado) e as suas orientações, com teto de ~1.500 tokens. Fica em `memoria/handoffs/<id>.json` e aparece na página Memória.

## Configuração

`.jig/config.toml`, criado pelo `jig init`:

```toml
[execucao]
permissao = "bypassPermissions"   # sessões do Claude Code; as regras do Jig valem em qualquer modo
rodadas = 3

# Um bloco por papel: tech_lead, advisor, developer, auditor.
# provider: anthropic (Claude Code) ou o id do provedor no OpenCode (ex.: openrouter).
[modelos.developer]
provider = "anthropic"
model = ""                        # vazio = o padrão do Claude Code (o painel mostra o nome real)
fallback_provider = "openrouter"
fallback_model = "<id do modelo no OpenRouter>"

# Modelo de um harness para quando um papel troca para ele e o fallback não é daquele lado.
[harness.opencode]
provider = "openrouter"
modelo = "<id do modelo no OpenRouter>"

[notificacao]
desktop = true
eventos = ["pr", "estacionado", "quota", "fim", "troca"]
persistente = ["pr", "estacionado"]   # ficam na tela até o clique
```

Os avisos do desktop usam o PowerShell no Windows, o `terminal-notifier` ou `osascript` no macOS e o `notify-send` no Linux. `JIG_NOTIFICAR=0` desliga. `JIG_HOME` muda a pasta `~/.jig`.

### Skills por papel

Os agentes só enxergam as skills do projeto (`.claude/skills/`, `.opencode/skills/`, `.agents/skills/`); as suas skills
globais ficam de fora. Prefira `.claude/skills/`, que o Claude Code e o OpenCode leem. Para escolher quais cada papel usa:

```toml
[skills]
tech_lead = ["arquitetura"]
advisor   = []          # nenhuma
developer = ["*"]       # todas as do projeto
auditor   = ["revisao"]
```

Papel fora da seção (ou sem a seção) usa todas as do projeto. No OpenCode, a sessão só recebe permissão para as skills
do papel. No Claude Code, uma skill fora da lista é recusada na chamada e aparece no log como "recusado"; com `[]`, a
ferramenta de skills nem aparece. Nos dois, a camada de processo do prompt diz quais o papel pode usar. O `jig doctor`
avisa quando um nome não existe no projeto, e a tela Agentes mostra as skills de cada papel.

## Desenvolvimento

```bash
uv sync
uv run pytest
uv run jig painel --porta 8799   # o front fica em src/jig/web (HTML + JavaScript puro)
```
