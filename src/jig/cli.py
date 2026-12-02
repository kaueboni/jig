"""Linha de comando do Jig."""

from __future__ import annotations

import sys
from pathlib import Path

import anyio
import typer

from jig import __version__

# No Windows, quando a saída vai para um pipe (como no shell do Claude Code), o Python usa cp1252
# e quebra ao imprimir "✓". Forçamos UTF-8 e trocamos o que não couber em vez de falhar.
for _fluxo in (sys.stdout, sys.stderr):
    try:
        _fluxo.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
from jig.doctor import AVISO, FALHA, OK, rodar_checagens

app = typer.Typer(help="Jig: PRDs entram, PRs saem.", no_args_is_help=True, add_completion=False)

_SIMBOLO = {OK: "✓", AVISO: "!", FALHA: "✗"}


def _versao(valor: bool) -> None:
    if valor:
        typer.echo(f"jig {__version__}")
        raise typer.Exit()


@app.callback()
def principal(
    versao: bool = typer.Option(False, "--version", callback=_versao, is_eager=True, help="Mostra a versão."),
) -> None:
    """Jig: um time de agentes que transforma PRDs em PRs."""


@app.command()
def doctor(
    quota: bool = typer.Option(
        False, "--quota", help="Faz uma chamada mínima pelo Agent SDK e mostra o estado da quota."
    ),
    opencode: bool = typer.Option(
        False, "--opencode", help="Sobe o OpenCode e faz uma chamada mínima em cada modelo não-Claude do projeto."
    ),
) -> None:
    """Confere se esta máquina tem o que o Jig precisa."""
    checagens = rodar_checagens()
    for c in checagens:
        typer.echo(f" {_SIMBOLO[c.estado]} {c.nome}: {c.detalhe}")

    _checar_skills()

    falhou = any(c.estado == FALHA for c in checagens)
    if quota:
        if falhou:
            typer.echo("\nCorrija as falhas acima antes de sondar a quota.")
            raise typer.Exit(1)
        _sondar_quota()
    if opencode and not _sondar_opencode():
        raise typer.Exit(1)
    if falhou:
        raise typer.Exit(1)


def _checar_skills() -> None:
    """No projeto atual: avisa skill do [skills] que não existe e mostra o que cada papel usa."""
    from jig import config, projeto, skills

    raiz = projeto.raiz_git(Path.cwd()) or Path.cwd()
    if not (raiz / ".jig" / "config.toml").exists():
        return
    cfg = config.carregar(raiz)
    if not isinstance(cfg.get("skills"), dict):
        return
    faltam = skills.desconhecidas(cfg, raiz)
    for secao, nomes in faltam.items():
        typer.echo(f" {_SIMBOLO[AVISO]} skills do {secao}: não existe no projeto: {', '.join(nomes)} "
                   f"(confira o nome em {', '.join(skills.PASTAS)})")
    if not faltam:
        resumo = "; ".join(f"{s}: {skills.rotulo(skills.permitidas(cfg, p, raiz))}" for p, s in config.SECOES_PAPEL.items())
        typer.echo(f" {_SIMBOLO[OK]} skills por papel: {resumo}")


def _sondar_opencode() -> bool:
    from pathlib import Path

    from jig import config, projeto
    from jig.runtime import opencode as oc

    raiz = projeto.raiz_git(Path.cwd()) or Path.cwd()
    modelos: list[tuple[str, str]] = []
    if (raiz / ".jig" / "config.toml").exists():
        cfg = config.carregar(raiz)
        for papel in config.SECOES_PAPEL:
            m = config.modelo_do_papel(cfg, papel)
            for prov, mod in ((m.provider, m.model), (m.fallback_provider, m.fallback_model)):
                if prov and prov != "anthropic" and (prov, mod) not in modelos:
                    modelos.append((prov, mod))
    if not modelos:
        modelos = [config.FALLBACK_PADRAO]
    typer.echo("")
    typer.echo(f"Sondando o OpenCode em {raiz} ({', '.join(f'{p}/{m}' for p, m in modelos)})...")
    resultado = anyio.run(oc.sondar, raiz, modelos)
    typer.echo(f"Detalhe salvo em {oc.salvar_sonda(resultado)}")
    if resultado.get("erro"):
        typer.echo(f" ✗ OpenCode: {resultado['erro']}")
        return False
    typer.echo(f" ✓ OpenCode {resultado.get('versao')} · provedores conectados: {', '.join(resultado.get('conectados') or []) or 'nenhum'}")
    tudo_ok = True
    for item in resultado["modelos"]:
        if item["ok"]:
            typer.echo(f" ✓ {item['provider']}/{item['model']}: respondeu ({item['tokens']} tokens)")
        else:
            tudo_ok = False
            typer.echo(f" ✗ {item['provider']}/{item['model']}: {item['erro']}")
            if item["provider"] not in (resultado.get("conectados") or []):
                typer.echo(f"   Conecte com `opencode auth login` e escolha {item['provider']} (para o Gemini, chave do AI Studio).")
            elif item.get("tipo_erro") == "configuracao":
                typer.echo(f"   Troque o modelo em .jig/config.toml (`opencode models {item['provider']}` lista os disponíveis).")
    return tudo_ok


@app.command()
def init(
    sim: bool = typer.Option(False, "--sim", "-y", help="Não pede confirmação."),
    forcar: bool = typer.Option(False, "--forcar", help="Reescreve um config.toml que já existe."),
) -> None:
    """Prepara o projeto atual para o Jig: detecta, mostra e cria a pasta .jig/."""
    from pathlib import Path

    from jig import projeto, registro

    d = projeto.detectar(Path.cwd())
    if d is None:
        typer.echo("Esta pasta não está dentro de um repositório git.")
        raise typer.Exit(1)

    config = d.raiz / projeto.PASTA / "config.toml"
    if config.exists() and not forcar:
        typer.echo(f"O Jig já está configurado aqui ({config}). Use --forcar para reescrever.")
        raise typer.Exit(1)

    typer.echo(f"Projeto: {d.nome}  ({d.raiz})")
    typer.echo(f"  branch principal: {d.branch_principal}")
    typer.echo(f"  GitHub:           {d.github or '—'}")
    typer.echo(f"  CLAUDE.md:        {'sim' if d.tem_claude_md else 'não'}   AGENTS.md: {'sim' if d.tem_agents_md else 'não'}")
    typer.echo(f"  skills:           .claude/skills {d.skills_claude} · .opencode/skills {d.skills_opencode}")
    if not d.partes:
        typer.echo("  partes:           nenhuma reconhecida")
    for p in d.partes:
        rotulo = "raiz" if p.pasta == "." else f"{p.pasta}/"
        typer.echo(f"  [{rotulo}] testes: {p.testes or '—'}   lint: {p.lint or '—'}")
    for aviso in d.avisos:
        typer.echo(f" ! {aviso}")
    typer.echo("\nVai criar .jig/ (config.toml, backlog/, INBOX.md), pôr .jig/ no .gitignore e registrar o projeto.")
    typer.echo("Nada no seu código, no CLAUDE.md ou em .claude/ é alterado.")

    if not sim and not typer.confirm("Continuar?", default=True):
        raise typer.Exit(1)

    base = projeto.criar_pasta(d)
    mudou_gitignore = projeto.garantir_gitignore(d.raiz)
    novo = registro.registrar(d.raiz, d.nome)
    typer.echo(f"\n ✓ {base} criada")
    if mudou_gitignore:
        typer.echo(" ✓ .jig/ acrescentada ao .gitignore (lembre de commitar essa linha)")
    typer.echo(" ✓ projeto registrado" if novo else " ✓ projeto já estava registrado")
    typer.echo(f"\nRevise {base / 'config.toml'} se algum comando estiver errado.")
    typer.echo("Próximo passo: `jig claude instalar` (uma vez por máquina) e `/prd <ideia>` no Claude Code.")


@app.command()
def projetos() -> None:
    """Lista os projetos registrados nesta máquina."""
    from jig import registro

    lista = registro.listar()
    if not lista:
        typer.echo("Nenhum projeto registrado. Rode `jig init` dentro de um repositório.")
        return
    for p in lista:
        typer.echo(f" • {p['nome']}  {p['caminho']}")


def _sondar_quota() -> None:
    from jig.quota import resumir, salvar, sondar

    typer.echo("\nSondando a quota (uma chamada mínima pelo Agent SDK)...")
    sonda = anyio.run(sondar)
    linhas, veredito = resumir(sonda)
    for linha in linhas:
        typer.echo(f"  {linha}")
    typer.echo("")
    for linha in veredito:
        typer.echo(f" → {linha}")
    typer.echo(f"\nResposta completa salva em {salvar(sonda)}")


# ---------------------------------------------------------------- jig prd

prd_app = typer.Typer(help="PRDs: criar, conferir e pôr na fila.", no_args_is_help=True)
app.add_typer(prd_app, name="prd")


def _backlog():
    from pathlib import Path

    from jig import projeto

    raiz = projeto.raiz_git(Path.cwd())
    base = raiz / projeto.PASTA if raiz else None
    if base is None or not (base / "config.toml").exists():
        typer.echo("O Jig não está configurado neste projeto. Rode `jig init` na raiz do repositório.")
        raise typer.Exit(1)
    return base / "backlog"


def _abrir(alvo: str):
    from jig import prd

    backlog = _backlog()
    caminho = prd.encontrar(backlog, alvo)
    if caminho is None:
        typer.echo(f"PRD não encontrado: {alvo}")
        raise typer.Exit(1)
    try:
        return backlog, caminho, prd.ler(caminho)
    except ValueError as e:
        typer.echo(f"{caminho.name}: {e}")
        raise typer.Exit(1)


def _mostrar_resultado(r) -> None:
    for e in r.erros:
        typer.echo(f" ✗ {e}")
    for a in r.avisos:
        typer.echo(f" ! {a}")


@prd_app.command("novo")
def prd_novo(
    titulo: str = typer.Argument(..., help="Título curto do PRD."),
    tipo: str = typer.Option("feature", "--tipo", "-t", help="feature, bug ou refatoracao."),
    sessao: str = typer.Option(None, "--sessao", help="ID da sessão do Claude Code (o /prd passa sozinho): entra no custo do PRD."),
) -> None:
    """Cria um PRD no backlog a partir do modelo do tipo escolhido."""
    from jig import prd

    if tipo not in prd.TIPOS:
        typer.echo(f"Tipo inválido: {tipo}. Use {', '.join(prd.TIPOS)}.")
        raise typer.Exit(1)
    caminho = prd.criar(_backlog(), titulo, tipo)
    if sessao:
        prd.anotar_sessao(caminho, sessao)
    typer.echo(f"Criado: {caminho}")
    typer.echo("Preencha as seções com [PREENCHER] (ou use /prd no Claude Code) e rode `jig prd checar`.")


@prd_app.command("listar")
def prd_listar() -> None:
    """Lista os PRDs do backlog com tipo, status e tamanho."""
    from jig import prd

    prds = prd.listar(_backlog())
    if not prds:
        typer.echo("Backlog vazio. Crie um PRD com `jig prd novo` ou `/prd` no Claude Code.")
        return
    for p in prds:
        typer.echo(f" {p.id:8} {p.status:12} {p.tipo:12} {str(p.meta.get('tamanho', '?')):2} {p.titulo}")


@prd_app.command("checar")
def prd_checar(
    alvo: str = typer.Argument(..., help="Id (PRD-001 ou 1) ou caminho do arquivo."),
    sessao: str = typer.Option(None, "--sessao", help="ID da sessão do Claude Code (o /prd passa sozinho): entra no custo do PRD."),
) -> None:
    """Confere a regra de pronto (só anota a sessão do /prd, se vier)."""
    from jig import prd

    backlog, caminho, p = _abrir(alvo)
    if sessao:
        prd.anotar_sessao(caminho, sessao)
    r = prd.checar(p, {x.id for x in prd.listar(backlog)})
    _mostrar_resultado(r)
    if r.pronto:
        typer.echo(f" ✓ {p.id} passa na regra de pronto. Para pôr na fila: jig prd pronto {p.id}")
    else:
        raise typer.Exit(1)


@prd_app.command("pronto")
def prd_pronto(
    alvo: str = typer.Argument(..., help="Id (PRD-001 ou 1) ou caminho do arquivo."),
    sessao: str = typer.Option(None, "--sessao", help="ID da sessão do Claude Code (o /prd passa sozinho): entra no custo do PRD."),
) -> None:
    """Confere a regra de pronto e, se passar, muda o status para `pronto` (entra na fila)."""
    from jig import prd

    backlog, caminho, p = _abrir(alvo)
    if sessao:
        prd.anotar_sessao(caminho, sessao)
    r = prd.checar(p, {x.id for x in prd.listar(backlog)})
    _mostrar_resultado(r)
    if not r.pronto:
        typer.echo(f"\n{p.id} continua em {p.status}: corrija os erros acima.")
        raise typer.Exit(1)
    if p.status in ("em-execucao", "estacionado"):
        from jig import executor

        if executor.trava_ativa() is not None:
            typer.echo(f"{p.id} está em {p.status} e há um turno rodando; espere ou use `jig parar`.")
            raise typer.Exit(1)
        typer.echo(f" ✓ {p.id} estava em {p.status}; volta para a fila e retoma de onde parou.")
    elif p.status not in ("rascunho", "pronto"):
        typer.echo(f"{p.id} está em {p.status}; não volta para a fila.")
        raise typer.Exit(1)
    prd.mudar_status(caminho, "pronto")
    typer.echo(f" ✓ {p.id} está pronto e entra na fila.")


# ---------------------------------------------------------------- jig claude

claude_app = typer.Typer(help="Integração com o Claude Code.", no_args_is_help=True)
app.add_typer(claude_app, name="claude")


@claude_app.command("instalar")
def claude_instalar(
    forcar: bool = typer.Option(False, "--forcar", help="Sobrescreve comandos que você editou."),
) -> None:
    """Instala os comandos do Jig (/prd) no Claude Code, para todos os projetos."""
    from jig import claude

    for nome, situacao in claude.instalar(forcar):
        if situacao == "editado":
            typer.echo(f" ! /{nome}: você editou este comando; use --forcar para substituir")
        else:
            typer.echo(f" ✓ /{nome}: {situacao}")
    typer.echo(f"Pasta: {claude.pasta_comandos()}")


# ---------------------------------------------------------------- turno: run, status, parar, assistir


@app.command()
def run(
    projeto: str = typer.Option(None, "--projeto", "-p", help="Só este projeto (nome em `jig projetos`)."),
    max_prds: int = typer.Option(None, "--max", help="Para depois de N PRDs."),
    sem_pr: bool = typer.Option(False, "--sem-pr", help="Não faz push nem abre PR (fica só na branch local)."),
    detalhe: bool = typer.Option(False, "--detalhe", help="Mostra também o texto dos agentes."),
) -> None:
    """Pega os PRDs prontos e leva cada um até um PR em rascunho."""
    from jig import executor
    from jig.eventos import Registro
    from jig.runtime.roteador import Roteador

    registro = Registro(mostrar=typer.echo)

    async def principal_async():
        async with Roteador(registro, detalhe) as sessao:
            return await executor.rodar_turno(sessao, registro, projeto, max_prds, sem_pr)

    try:
        resumo = anyio.run(principal_async)
    except KeyboardInterrupt:
        typer.echo("\nInterrompido. O PRD em andamento volta para a fila e retoma de onde parou.")
        raise typer.Exit(130)
    except Exception as e:
        import traceback

        registro(f"erro: {type(e).__name__}: {e}", traceback=traceback.format_exc())
        typer.echo(f"\nErro: {type(e).__name__}: {e or '(sem mensagem)'}")
        typer.echo(traceback.format_exc())
        raise typer.Exit(1)
    if resumo.get("erro"):
        typer.echo(f"\nErro no turno: {resumo['erro']} (detalhe em `jig status` e em ~/.jig/logs)")
    if resumo.get("pr-aberto"):
        typer.echo("\nPRs para revisar: " + ", ".join(resumo["pr-aberto"]))
    if resumo.get("estacionado"):
        typer.echo("Estacionados (veja .jig/INBOX.md): " + ", ".join(resumo["estacionado"]))


@app.command()
def status() -> None:
    """Mostra se há um turno rodando, a quota e a fila de cada projeto."""
    from jig import executor, prd, registro
    from jig.eventos import arquivo_do_dia, formatar
    import json as _json
    from pathlib import Path

    trava = executor.trava_ativa()
    typer.echo(f"Turno: {'rodando desde ' + str(trava.get('inicio', '?')) if trava is not None else 'parado'}")
    q = executor.ler_quota()
    if q:
        typer.echo(f"Quota (às {q.get('em', '?')[11:16]}): semana {executor._pct(q.get('semanal'))}, 5 horas {executor._pct(q.get('cinco_horas'))}")
    for proj in registro.listar():
        backlog = Path(proj["caminho"]) / ".jig" / "backlog"
        prds = prd.listar(backlog) if backlog.exists() else []
        contagem = {}
        for p in prds:
            contagem[p.status] = contagem.get(p.status, 0) + 1
        texto = ", ".join(f"{n} {s}" for s, n in contagem.items()) or "backlog vazio"
        typer.echo(f" • {proj['nome']}: {texto}")
    log = arquivo_do_dia()
    if log.exists():
        typer.echo("\nÚltimos eventos:")
        for linha in log.read_text(encoding="utf-8").splitlines()[-8:]:
            typer.echo("  " + formatar(_json.loads(linha)))


@app.command()
def notificar(
    texto: str = typer.Argument("Se você está vendo isto, os avisos do Jig funcionam.", help="Texto do aviso."),
    abrir: str = typer.Option(None, "--abrir", help="Link aberto ao clicar (ex.: a URL de um PR)."),
    persistente: bool = typer.Option(False, "--persistente", help="Fica na tela até você clicar, como PR pronto e estacionado."),
) -> None:
    """Mostra um aviso de teste no desktop, como os do turno."""
    import platform

    from jig import notificacao

    if not notificacao.avisar("teste", texto, abrir=abrir, evento="fim", fixo=persistente):
        typer.echo("Avisos desligados (JIG_NOTIFICAR=0) ou o sistema recusou o aviso.")
        raise typer.Exit(1)
    typer.echo(f"Aviso enviado ({platform.system()}). Se não apareceu:")
    typer.echo(" • Windows: veja o Não Perturbe e se as notificações do 'Windows PowerShell' estão ligadas;")
    typer.echo("   rode `$ExecutionContext.SessionState.LanguageMode` no PowerShell: precisa ser FullLanguage.")
    typer.echo(" • macOS: libere as notificações do app do terminal (ou instale terminal-notifier);")
    typer.echo("   para ficar na tela, mude o estilo dele para 'Alertas' em Ajustes > Notificações.")
    typer.echo(" • Linux: instale notify-send (libnotify).")


@app.command()
def parar() -> None:
    """Pede para o turno parar na próxima fronteira de tarefa (depois do commit)."""
    from jig import executor

    if executor.trava_ativa() is None:
        typer.echo("Nenhum turno rodando.")
        return
    executor.pedir_parada()
    typer.echo("Pedido registrado: o turno para depois da sessão atual, sem perder trabalho.")


@app.command()
def assistir() -> None:
    """Acompanha ao vivo o que o Jig está fazendo (Ctrl+C para sair)."""
    from jig.eventos import seguir

    try:
        for linha in seguir():
            typer.echo(linha)
    except KeyboardInterrupt:
        pass


@app.command()
def responder(
    alvo: str = typer.Argument(..., help="O PRD estacionado: PRD-003 ou projeto/PRD-003."),
    texto: str = typer.Argument("", help="Sua orientação (para as ações que pedem texto)."),
    acao: str = typer.Option(None, "--acao", "-a", help="orientar, aprovar, pular ou retomar (padrão: a sugerida)."),
    projeto: str = typer.Option(None, "--projeto", "-p", help="Projeto, quando o id existe em mais de um."),
    sem_regra: bool = typer.Option(False, "--sem-regra", help="Não propõe uma regra a partir da resposta."),
) -> None:
    """Responde à pendência de um PRD estacionado; ele volta para o topo da fila."""
    from jig import hitl
    from jig.eventos import Registro

    try:
        local = hitl.localizar(alvo, projeto, cwd=Path.cwd())
        if acao is None and not texto:  # sem nada: mostra a pendência
            from jig.estado import EstadoPrd

            pend = EstadoPrd.carregar(local.raiz, local.prd_id).pendencia
            if not pend:
                typer.echo(f"{local.projeto}/{local.prd_id} não está esperando resposta.")
                raise typer.Exit(1)
            typer.echo(f"{local.projeto}/{local.prd_id} · {pend['rotulo']}\n\n{pend['pergunta']}\n\n{pend['contexto']}\n")
            for a in pend["acoes"]:
                marca = " (sugerida)" if a["id"] == pend.get("sugestao") else ""
                typer.echo(f"  --acao {a['id']}{marca}: {a['rotulo']}. {a['descricao']}")
                if a.get("sugerido"):
                    typer.echo(f"      sugestão do advisor: {a['sugerido']}")
            return
        r = hitl.responder(local, acao, texto, registro=Registro(mostrar=None))
    except hitl.RespostaInvalida as e:
        typer.echo(f"Erro: {e}", err=True)
        raise typer.Exit(1)
    typer.echo(f"{local.projeto}/{local.prd_id}: {r['rotulo']}. Voltou para o topo da fila; o próximo `jig run` continua dele.")
    if r.get("texto") and not sem_regra:
        typer.echo("Vendo se a resposta vira uma regra para as próximas vezes…")
        proposta = propor_regra(local, r)
        if proposta:
            typer.echo(f"Regra proposta {proposta.id} ({', '.join(proposta.papeis)}): {proposta.texto}")
            typer.echo(f"  aprove com `jig regras aprovar {proposta.id}` ou pelo painel; só vale depois disso.")


def propor_regra(local, resposta: dict):
    """Roda a sessão curta de proposta (modelo do advisor). Falhas não atrapalham a resposta."""
    from jig import config, regras
    from jig.eventos import Registro
    from jig.runtime.roteador import Roteador

    registro = Registro(mostrar=None)

    async def principal():
        async with Roteador(registro) as rot:
            return await regras.propor(local.raiz, local.projeto, local.prd_id, resposta, config.carregar(local.raiz), rot, registro)

    try:
        return anyio.run(principal)
    except Exception as e:  # sem rede, sem harness: a resposta já foi gravada
        typer.echo(f"(não consegui propor uma regra: {e})")
        return None


regras_app = typer.Typer(help="Regras aprendidas: só valem com a sua aprovação.", no_args_is_help=True)
app.add_typer(regras_app, name="regras")


def _projeto_atual(projeto: str | None):
    from jig import registro as reg
    from jig import projeto as projmod

    lista = reg.listar()
    if projeto:
        achado = next((p for p in lista if p["nome"] == projeto), None)
    else:
        raiz = projmod.raiz_git(Path.cwd())
        achado = next((p for p in lista if raiz and Path(p["caminho"]).resolve() == Path(raiz).resolve()), None)
    if achado is None:
        typer.echo("Rode dentro de um projeto registrado ou use --projeto.", err=True)
        raise typer.Exit(1)
    return achado["nome"], Path(achado["caminho"])


@regras_app.command("listar")
def regras_listar(projeto: str = typer.Option(None, "--projeto", "-p")) -> None:
    """Propostas primeiro, depois as regras ativas e desativadas."""
    from jig import regras

    nome, raiz = _projeto_atual(projeto)
    for p in regras.propostas(raiz):
        typer.echo(f"proposta {p.id} · {', '.join(p.papeis)} · {p.origem}\n  {p.texto}")
    for r in regras.todas(raiz):
        estado = "" if r.ativa else " (desativada)"
        typer.echo(f"{r.id} · {r.escopo} · {', '.join(r.papeis)}{estado}\n  {r.texto}")
    for papel, n in regras.excesso(raiz).items():
        typer.echo(f"! {papel} tem {n} regras ativas (limite {regras.LIMITE_POR_PAPEL}): consolide em {regras.arquivo_projeto(raiz)}")


@regras_app.command("aprovar")
def regras_aprovar(
    rid: str = typer.Argument(..., help="R4"),
    projeto: str = typer.Option(None, "--projeto", "-p"),
    texto: str = typer.Option(None, "--texto", help="Troca o texto antes de aprovar."),
    global_: bool = typer.Option(False, "--global", help="Vale para todos os projetos."),
    papeis: str = typer.Option(None, "--papeis", help="developer,auditor"),
) -> None:
    """Aprova uma regra proposta: ela entra no prompt dos papéis escolhidos."""
    from jig import regras

    nome, raiz = _projeto_atual(projeto)
    try:
        r = regras.aprovar(raiz, rid.upper(), texto, "global" if global_ else None, papeis.split(",") if papeis else None)
    except KeyError as e:
        typer.echo(f"Erro: {e.args[0]}", err=True)
        raise typer.Exit(1)
    typer.echo(f"{r.id} aprovada ({r.escopo}, {', '.join(r.papeis)}). Editar ou desativar: {r.arquivo}")


@regras_app.command("descartar")
def regras_descartar(rid: str = typer.Argument(...), projeto: str = typer.Option(None, "--projeto", "-p")) -> None:
    """Descarta uma regra proposta."""
    from jig import regras

    nome, raiz = _projeto_atual(projeto)
    try:
        regras.descartar(raiz, rid.upper())
    except KeyError as e:
        typer.echo(f"Erro: {e.args[0]}", err=True)
        raise typer.Exit(1)
    typer.echo(f"{rid.upper()} descartada.")


@app.command()
def trocar(
    alvo: str = typer.Argument(..., help="O PRD: PRD-003 ou projeto/PRD-003."),
    para: str = typer.Option(..., "--para", help="claude-code ou opencode."),
    papel: str = typer.Option("developer", "--papel", help="tech-lead, advisor, developer ou auditor."),
    projeto: str = typer.Option(None, "--projeto", "-p", help="Projeto, quando o id existe em mais de um."),
) -> None:
    """Troca o harness de um papel neste PRD, com handoff. Rodando, vale a partir da próxima sessão."""
    from jig import hitl, troca
    from jig.eventos import Registro

    try:
        local = hitl.localizar(alvo, projeto, cwd=Path.cwd())
        r = troca.pedir(local, papel, para, registro=Registro(mostrar=None))
    except (hitl.RespostaInvalida, troca.TrocaInvalida) as e:
        typer.echo(f"Erro: {e}", err=True)
        raise typer.Exit(1)
    nome = troca.NOMES.get(r["para"], r["para"])
    if r["situacao"] == "igual":
        typer.echo(f"O {papel} do {local.prd_id} já está no {nome}.")
    elif r["situacao"] == "pendente":
        typer.echo(f"Pedido: o {papel} do {local.prd_id} passa para o {nome} a partir da próxima sessão (o handoff sai na hora da troca).")
    elif r["handoff"]:
        typer.echo(f"O {papel} do {local.prd_id} agora roda no {nome}. Handoff {r['handoff']} entregue na próxima sessão.")
    else:
        typer.echo(f"O {papel} do {local.prd_id} vai rodar no {nome} (o PRD ainda não rodou: sem handoff).")


@app.command()
def painel(
    porta: int = typer.Option(8765, "--porta", help="Porta local (127.0.0.1)."),
    sem_abrir: bool = typer.Option(False, "--sem-abrir", help="Não abre o navegador."),
) -> None:
    """Abre o painel no navegador (só nesta máquina)."""
    from jig import painel as painelmod

    painelmod.servir(porta, abrir=not sem_abrir, mostrar=typer.echo)
