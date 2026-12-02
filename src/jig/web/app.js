// Painel do Jig: JavaScript puro. Lê /api/retrato a cada 2 s e /api/eventos de forma incremental;
// as ações vão por POST. Tudo que vem do servidor passa por esc() antes de entrar na página.
'use strict';
{
const $ = id => document.getElementById(id);
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const kfmt = n => { n = Number(n) || 0; return n >= 1e6 ? (n / 1e6).toFixed(1).replace('.', ',') + 'M' : n >= 1000 ? Math.round(n / 1000) + 'k' : String(Math.round(n)); };
// sub: os provedores que o config usa em cada harness (vem do /api/retrato, ex.: OpenCode · OpenRouter)
const HAR = {'claude-code': {nome: 'Claude Code', sub: '', cor: 'var(--claude)'}, opencode: {nome: 'OpenCode', sub: '', cor: 'var(--gemini)'}};
const corDe = h => HAR[h]?.cor || 'var(--wait)';
// skills do papel: null = todas as do projeto (sem [skills] no config)
const skillsPill = a => {
  if (!('skills' in a)) return '';
  const r = a.skills === null ? 'todas do projeto' : a.skills.length ? a.skills.join(', ') : 'nenhuma';
  const falta = (a.skills_faltando || []).length ? `<span class="pill" style="color:var(--bad)" title="no config, mas não existe no projeto">não existe: ${esc(a.skills_faltando.join(', '))}</span>` : '';
  return `<span class="pill">skills: ${esc(r)}</span>${falta}`;
};
const grupo = h => `${esc(HAR[h]?.nome || h)}${HAR[h]?.sub ? ` <span>· ${esc(HAR[h].sub)}</span>` : ''}`;
const viaProvedor = () => {
  const ls = Object.values(HAR).filter(h => h.sub).map(h => `o ${h.nome} usa ${esc(h.sub)}`);
  return ls.length ? ' ' + ls.join('; ').replace(/^o/, 'O') + '.' : '';
};

/* ---------- ícones ---------- */
const ICO = {
  espera: '<svg class="ico" viewBox="0 0 16 16" aria-label="esperando você"><circle cx="8" cy="8" r="6.5" fill="none" stroke="var(--wait)" stroke-width="1.6"/><rect x="5.6" y="5" width="1.6" height="6" rx=".5" fill="var(--wait)"/><rect x="8.8" y="5" width="1.6" height="6" rx=".5" fill="var(--wait)"/></svg>',
  rodando: '<svg class="ico" viewBox="0 0 16 16" aria-label="rodando"><circle cx="8" cy="8" r="6.5" fill="none" stroke="var(--run)" stroke-width="1.6" opacity=".35"/><path d="M8 1.5a6.5 6.5 0 0 1 6.5 6.5" fill="none" stroke="var(--run)" stroke-width="1.6" stroke-linecap="round"><animateTransform attributeName="transform" type="rotate" from="0 8 8" to="360 8 8" dur="1.2s" repeatCount="indefinite"/></path><circle cx="8" cy="8" r="2.6" fill="var(--run)"/></svg>',
  fila: '<svg class="ico" viewBox="0 0 16 16" aria-label="na fila"><circle cx="8" cy="8" r="6.5" fill="none" stroke="var(--mute)" stroke-width="1.6" stroke-dasharray="2.5 2.2"/></svg>',
  revisar: '<svg class="ico" viewBox="0 0 16 16" aria-label="pronto para revisar"><circle cx="8" cy="8" r="7" fill="var(--ok)"/><path d="M5 8.2l2 2 4-4.3" fill="none" stroke="#fff" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  rascunho: '<svg class="ico" viewBox="0 0 16 16" aria-label="rascunho"><circle cx="8" cy="8" r="6.5" fill="none" stroke="var(--faint)" stroke-width="1.6" stroke-dasharray="0.1 2.6" stroke-linecap="round"/></svg>',
  fim: '<svg class="ico" viewBox="0 0 16 16" aria-label="turno"><circle cx="8" cy="8" r="6.5" fill="none" stroke="var(--mute)" stroke-width="1.6"/><rect x="5.5" y="5.5" width="5" height="5" rx="1" fill="var(--mute)"/></svg>',
  proposta: '<svg class="ico" viewBox="0 0 16 16" aria-label="regra proposta"><path d="M3 2.5h7.5L13 5v8.5H3z" fill="none" stroke="var(--wait)" stroke-width="1.5" stroke-linejoin="round"/><path d="M8 6v4M6 8h4" stroke="var(--wait)" stroke-width="1.5" stroke-linecap="round"/></svg>',
  ativa: '<svg class="ico" viewBox="0 0 16 16" aria-label="regra ativa"><path d="M3 2.5h7.5L13 5v8.5H3z" fill="none" stroke="var(--ok)" stroke-width="1.5" stroke-linejoin="round"/><path d="M5.5 8.4l1.7 1.6 3.3-3.4" fill="none" stroke="var(--ok)" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  hAberto: '<svg class="ico" viewBox="0 0 16 16" aria-label="handoff aberto"><path d="M2.5 5.5h9l-2.5-2.5M13.5 10.5h-9L7 13" fill="none" stroke="var(--wait)" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  hConsumido: '<svg class="ico" viewBox="0 0 16 16" aria-label="handoff entregue"><path d="M2.5 5.5h9l-2.5-2.5M13.5 10.5h-9L7 13" fill="none" stroke="var(--faint)" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  pagina: '<svg class="ico" viewBox="0 0 16 16" aria-label="página"><path d="M4 2.5h5.5L12 5v8.5H4z M9.5 2.5V5H12M6 8h4M6 10.5h4" fill="none" stroke="var(--mute)" stroke-width="1.3" stroke-linejoin="round"/></svg>',
  papel: '<svg class="ico" viewBox="0 0 16 16" aria-label="agente"><circle cx="8" cy="5.5" r="2.6" fill="none" stroke="var(--mute)" stroke-width="1.5"/><path d="M3 13.5c.6-2.6 2.6-4 5-4s4.4 1.4 5 4" fill="none" stroke="var(--mute)" stroke-width="1.5" stroke-linecap="round"/></svg>'
};
const NAVICO = {
  inbox: '<svg class="ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M2 9.5V13h12V9.5M2 9.5 4 3h8l2 6.5M2 9.5h3.5l1 1.5h3l1-1.5H14" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/></svg>',
  rodando: '<svg class="ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M5 3.5v9l7-4.5z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/></svg>',
  fila: '<svg class="ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M3 4h10M3 8h10M3 12h6" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>',
  revisar: '<svg class="ico" viewBox="0 0 16 16" aria-hidden="true"><circle cx="5" cy="4" r="1.6" fill="none" stroke="currentColor" stroke-width="1.3"/><circle cx="5" cy="12" r="1.6" fill="none" stroke="currentColor" stroke-width="1.3"/><circle cx="11" cy="12" r="1.6" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M5 5.6v4.8M11 10.4V7a2 2 0 0 0-2-2H7" fill="none" stroke="currentColor" stroke-width="1.3"/></svg>',
  rascunho: '<svg class="ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M4 2.5h5.5L12 5v8.5H4z M9.5 2.5V5H12" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/></svg>',
  regras: '<svg class="ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M3 3.5c1.7-.8 3.3-.8 5 0v10c-1.7-.8-3.3-.8-5 0zM8 3.5c1.7-.8 3.3-.8 5 0v10c-1.7-.8-3.3-.8-5 0z" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/></svg>',
  memoria: '<svg class="ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M5.5 3.5a2.5 2.5 0 0 0-2.4 3.2A2.5 2.5 0 0 0 4 11.2a2.4 2.4 0 0 0 4 1.3V4.3a2.5 2.5 0 0 0-2.5-.8zM10.5 3.5a2.5 2.5 0 0 1 2.4 3.2 2.5 2.5 0 0 1-.9 4.5 2.4 2.4 0 0 1-4 1.3" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/></svg>',
  agentes: '<svg class="ico" viewBox="0 0 16 16" aria-hidden="true"><circle cx="5.5" cy="6" r="2" fill="none" stroke="currentColor" stroke-width="1.3"/><circle cx="11" cy="6" r="2" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M2 13c.4-2 1.8-3 3.5-3s3.1 1 3.5 3M8.2 11c.6-.7 1.6-1 2.8-1 1.7 0 3.1 1 3.5 3" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/></svg>',
  tokens: '<svg class="ico" viewBox="0 0 16 16" aria-hidden="true"><path d="M3 13V8M7 13V4M11 13V9M14 13H2" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>'
};
const VIEWS = [['inbox', 'Inbox'], ['rodando', 'Rodando'], ['fila', 'Fila'], ['revisar', 'Para revisar'], ['rascunho', 'Rascunhos'], ['regras', 'Regras aprendidas'], ['memoria', 'Memória'], ['agentes', 'Agentes'], ['tokens', 'Tokens']];
const PAPEIS = ['tech-lead', 'advisor', 'developer', 'auditor'];

/* ---------- servidor ---------- */
const TOKEN = document.querySelector('meta[name="jig-token"]').content;
class ErroApi extends Error { constructor(msg, status) { super(msg); this.status = status; } }
async function api(caminho, corpo) {
  const opcoes = {headers: {'X-Jig-Token': TOKEN}, cache: 'no-store'};
  if (corpo !== undefined) { opcoes.method = 'POST'; opcoes.headers['Content-Type'] = 'application/json'; opcoes.body = JSON.stringify(corpo); }
  let r;
  try { r = await fetch(caminho, opcoes); } catch (e) { throw new ErroApi('sem conexão com o jig painel', 0); }
  let dados = {};
  try { dados = await r.json(); } catch (e) { /* corpo vazio */ }
  if (!r.ok) throw new ErroApi(dados.erro || `erro ${r.status}`, r.status);
  return dados;
}

/* ---------- tempo (minutos desde a época, no relógio do servidor) ---------- */
const tmin = iso => iso ? Date.parse(iso) / 60000 : null;
const agora = () => (Date.now() - S.offset) / 60000;
const relogio = m => new Date(m * 60000).toTimeString().slice(0, 5);
const dur = m => m <= 0 ? '—' : m < 1 ? '<1min' : m < 60 ? `${Math.round(m)}min` : `${Math.floor(m / 60)}h${String(Math.round(m % 60)).padStart(2, '0')}`;
const ha = iso => { if (!iso) return ''; const d = agora() - tmin(iso); return d < 1 ? 'agora' : d < 60 ? `${Math.round(d)}min` : d < 1440 ? `${Math.floor(d / 60)}h` : `${Math.floor(d / 1440)}d`; };
const linkSeguro = u => /^https:\/\//.test(u || '') ? u : '';

/* ---------- estado do painel ---------- */
const S = {
  data: null, offset: 0, view: 'inbox', proj: 'todos', sel: null, selSpan: null, aberto: false, erro: '', conexao: 'conectando', ocupado: false,
  rasc: {}, parAberto: new Set(), abertos: new Set(), lidos: new Set(), logs: {}, regras: null, memoria: {}, agentes: {}, tokens: null, tkPer: '30', tkDe: '', tkAte: '', tkSel: new Set(),
  ev: {arquivo: null, desde: 0, pronto: false}, ultimo: {rows: '', detail: '', navs: ''}
};
try { S.soFala = localStorage.getItem('jig.soFala') === '1'; } catch (e) { S.soFala = false; }
const prd = key => S.data?.prds.find(p => p.key === key);
const visivel = p => S.proj === 'todos' || p.proj === S.proj;
const projetos = () => S.data?.projetos || [];
const projAtual = () => S.proj !== 'todos' ? S.proj : (projetos().find(p => p.ok)?.nome || null);

function chaveFila(p) { return [p.ordem ?? Infinity, p.prioridade ?? 3, p.id]; }
function cmp(a, b) { for (let i = 0; i < a.length; i++) { if (a[i] < b[i]) return -1; if (a[i] > b[i]) return 1; } return 0; }
function filaOrdenada() {
  const ordemProj = Object.fromEntries(projetos().map((p, i) => [p.nome, i]));
  return (S.data?.prds || []).filter(p => p.status === 'fila').sort((a, b) => (ordemProj[a.proj] - ordemProj[b.proj]) || cmp(chaveFila(a), chaveFila(b)));
}

/* ---------- leitura periódica ---------- */
function prepararSpans(dados) {
  for (const p of dados.prds) for (const s of p.spans) { s._ini = tmin(s.ini); s._fim = s.fim ? tmin(s.fim) : null; }
}
async function carregarRetrato() {
  const dados = await api('/api/retrato');
  S.offset = Date.now() - Date.parse(dados.agora);
  prepararSpans(dados);
  for (const h of Object.keys(HAR)) HAR[h].sub = (dados.harnesses?.[h] || []).join(', ');
  S.data = dados;
}
async function carregarExtras() {
  const tarefas = [];
  if (S.view === 'regras' || S.view === 'inbox' || S.regras === null) tarefas.push(api('/api/regras').then(d => { S.regras = d; }));
  if (S.view === 'memoria') for (const p of projetos().filter(x => x.ok && (S.proj === 'todos' || x.nome === S.proj)))
    tarefas.push(api('/api/memoria?projeto=' + encodeURIComponent(p.nome)).then(d => { S.memoria[p.nome] = d; }));
  if (S.view === 'agentes' && projAtual()) { const pj = projAtual(); tarefas.push(api('/api/agentes?projeto=' + encodeURIComponent(pj)).then(d => { S.agentes[pj] = d; })); }
  if (S.view === 'tokens') tarefas.push(carregarTokens());
  await Promise.all(tarefas);
}
// pede o período escolhido e o anterior do mesmo tamanho (para a comparação); "Tudo" = até um ano
function faixaTokens() {
  const hoje = iso(new Date());
  if (S.tkPer === 'tudo') return [somaDias(hoje, -365), hoje];
  const [de, ate] = periodo(), n = Math.round((new Date(ate + 'T12:00') - new Date(de + 'T12:00')) / 864e5) + 1;
  return [somaDias(de, -n), ate];
}
async function carregarTokens() {
  const [de, ate] = faixaTokens(), chave = de + '|' + ate;
  const d = await api(`/api/tokens?desde=${de}&ate=${ate}`);
  if (chave === faixaTokens().join('|')) { S.tokens = d; S.tokensChave = chave; }
}
function mudouFaixa() { render('forcar'); carregarTokens().then(() => render('forcar')).catch(() => {}); }
async function carregarEventos() {
  const q = S.ev.arquivo ? `?arquivo=${encodeURIComponent(S.ev.arquivo)}&desde=${S.ev.desde}` : '?desde=0';
  const d = await api('/api/eventos' + q);
  const novos = d.eventos || [];
  for (const e of novos) if (e.sessao && S.logs[e.sessao]) S.logs[e.sessao].push({hora: e.hora, texto: e.texto || '', tipo: e.tipo || '', ok: e.ok, papel: e.papel || '', resultado: e.resultado || '', motivo: e.motivo || ''});
  if (S.ev.pronto) for (const e of novos) avisarEvento(e);  // a primeira leitura é histórico: não avisa
  S.ev.pronto = true;
  if (d.hoje && d.arquivo !== d.hoje) { S.ev.arquivo = d.hoje; S.ev.desde = 0; } else { S.ev.arquivo = d.arquivo; S.ev.desde = d.desde; }
}
async function carregarLog(sid) {
  if (!sid || S.logs[sid] || sid.startsWith('espera-')) return;
  S.logs[sid] = [];
  try { S.logs[sid] = (await api('/api/eventos?sessao=' + encodeURIComponent(sid))).eventos; } catch (e) { delete S.logs[sid]; }
  render();
}
let lendo = false;
async function ciclo() {
  if (lendo) return;
  lendo = true;
  try {
    await carregarRetrato();
    await Promise.all([carregarEventos(), carregarExtras()]);
    S.conexao = 'ok';
  } catch (e) {
    S.conexao = e.status === 403 ? 'token' : 'offline';
  } finally { lendo = false; }
  render();
}

/* ---------- avisos (toast e notificação do navegador) ---------- */
let toastT;
function notificar(tipo, titulo, texto) {
  const el = $('toast');
  el.innerHTML = `${ICO[tipo] || ICO.fim}<b>${esc(titulo)}</b><span>${esc(texto)}</span>`;
  el.hidden = false; clearTimeout(toastT); toastT = setTimeout(() => el.hidden = true, 4500);
}
function avisoNavegador(titulo, texto, tag) {
  if (!('Notification' in window) || Notification.permission !== 'granted') return;
  try { new Notification(titulo, {body: texto, tag}); } catch (e) { /* alguns navegadores só avisam por service worker */ }
}
function avisarEvento(e) {
  const quem = [e.projeto, e.prd].filter(Boolean).join(' · ');
  let titulo = '', texto = '', tipo = 'fim';
  if (e.tipo === 'estacionado') { titulo = `${quem} estacionou`; texto = e.pendencia?.pergunta || 'Esperando você na Inbox.'; tipo = 'espera'; }
  else if (e.tipo === 'pr_pronto') { titulo = `${quem} pronto para revisão`; texto = 'O PR está esperando o seu merge.'; tipo = 'revisar'; }
  else if (e.tipo === 'turno_fim' && e.motivo === 'esperando merge') { titulo = 'Nada para rodar'; texto = textoBloqueados(e.bloqueados) + '. Faça o merge para liberar.'; tipo = 'revisar'; }
  else if (e.tipo === 'turno_fim') { titulo = 'Turno terminado'; texto = `${(e.prs || []).length} PR(s) · ${(e.estacionados || []).length} esperando você`; }
  else if (e.tipo === 'troca_harness' && String(e.motivo || '').startsWith('automático')) {
    titulo = 'Troca automática de harness'; texto = `${quem}: ${e.papel} foi para o ${HAR[e.para]?.nome || e.para}${e.handoff ? ' com o handoff ' + e.handoff : ''}.`; tipo = 'hAberto';
  } else if (e.tipo === 'regra_proposta') { titulo = 'Regra proposta'; texto = 'Aprove na Inbox para valer nas próximas vezes.'; tipo = 'proposta'; }
  if (!titulo) return;
  notificar(tipo, titulo, texto);
  if (e.tipo !== 'regra_proposta') avisoNavegador(titulo, texto, `${e.tipo}-${quem}`);
}

/* ---------- ações ---------- */
async function executar(acao, corpo, sucesso) {
  if (S.ocupado) return;
  S.ocupado = true;
  try {
    const r = await api('/api/' + acao, corpo);
    if (sucesso) sucesso(r);
    await ciclo();
    return r;
  } catch (e) {
    notificar('fim', 'Não deu certo', e.message);
    throw e;
  } finally { S.ocupado = false; }
}
const rodar = () => executar('rodar', {}, () => notificar('rodando', 'Turno começando', 'Passa pelos projetos em sequência; você pode fechar o painel.')).catch(() => {});
const parar = () => executar('parar', {}, () => notificar('fim', 'Parada pedida', 'O turno termina depois da sessão atual, sem perder trabalho.')).catch(() => {});
function porNaFila(p) { executar('fila', {prd: p.key}, () => notificar('fila', `${p.id} está na fila`, `${p.proj} · roda no próximo turno.`)).catch(() => {}); }
function mover(key, dir) { executar('ordem', {prd: key, direcao: dir < 0 ? 'cima' : 'baixo'}).catch(() => {}); }
function marcarVisto(id) { executar('visto', {ids: [id]}, () => { S.sel = null; }).catch(() => {}); }
function trocarHarness(p) {
  const h = p.harness.developer;
  if (!h.pode_trocar) return notificar('fim', 'Sem modelo para o outro harness', `Configure o fallback do developer ou [harness.${h.outro}] no .jig/config.toml.`);
  executar('trocar', {prd: p.key, papel: 'developer', para: h.outro}, r => {
    const nome = HAR[r.para]?.nome || r.para;
    if (r.situacao === 'pendente') notificar('hAberto', `${p.id} vai continuar no ${nome}`, 'A sessão atual termina primeiro; a próxima sessão do developer recebe o handoff.');
    else if (r.handoff) notificar('hAberto', `${p.id} vai continuar no ${nome}`, `A próxima sessão do developer recebe o handoff ${r.handoff}.`);
    else notificar('hAberto', `${p.id} vai rodar no ${nome}`, 'Ainda não houve trabalho, então não há handoff: só troca o harness.');
  }).catch(() => {});
}
function responder(p, acao, texto) {
  executar('responder', {prd: p.key, acao: acao.id, texto}, () => {
    delete S.rasc[p.key];
    notificar('fila', `${p.id} voltou para o topo da fila`, texto ? 'Se a resposta valer para as próximas vezes, uma regra proposta aparece na Inbox.' : (S.data.turno.estado === 'rodando' ? 'O turno pega quando chegar a vez.' : 'Rode o turno quando quiser (⌘K → Rodar turno).'));
    S.sel = null;
  }).catch(e => { S.erro = e.message; render('forcar'); });
}
function decidirRegra(r, aprovar, dados) {
  const corpo = {projeto: r.proj, id: r.id, acao: aprovar ? 'aprovar' : 'descartar', ...(dados || {})};
  executar('regra', corpo, () => {
    delete S.rasc['regra-' + r.key];
    S.regras = null;
    if (aprovar) notificar('ativa', `Regra ${r.id} ativa`, corpo.escopo === 'global' ? `Vale para todos os projetos: ${corpo.papeis.join(', ')}.` : `Vale para ${r.proj}: ${corpo.papeis.join(', ')}.`);
    else notificar('fim', `Regra ${r.id} descartada`, 'Sua resposta continua valendo só para aquele PRD.');
    S.sel = null;
  }).catch(e => { S.erro = e.message; render('forcar'); });
}

/* ---------- listas ---------- */
const regrasPropostas = () => (S.regras?.propostas || []).filter(r => S.proj === 'todos' || r.proj === S.proj);
const regrasAtivas = () => (S.regras?.ativas || []).filter(r => r.ativa && (S.proj === 'todos' || !r.proj || r.proj === S.proj));
const regraDaInbox = i => (S.regras?.propostas || []).find(r => r.proj === i.proj && r.id === i.regra);
function visivelItem(i) { return i.tipo === 'fim' || S.proj === 'todos' || i.proj === S.proj; }
function handoffsVisiveis() {
  return Object.entries(S.memoria).filter(([pj]) => S.proj === 'todos' || pj === S.proj)
    .flatMap(([pj, m]) => m.handoffs.filter(h => h.status !== 'descartado').map(h => ({...h, _proj: pj, _key: `${pj}/${h.id}`})))
    .sort((a, b) => (a.status === 'aberto' ? 0 : 1) - (b.status === 'aberto' ? 0 : 1) || String(b.criado).localeCompare(String(a.criado)));
}
function paginasVisiveis() {
  return Object.entries(S.memoria).filter(([pj]) => S.proj === 'todos' || pj === S.proj)
    .flatMap(([pj, m]) => m.paginas.map(pg => ({...pg, _proj: pj, _key: `${pj}/pag/${pg.id}`})));
}
function itensDaVista() {
  const v = S.view;
  if (!S.data) return [];
  if (v === 'inbox') return S.data.inbox.filter(visivelItem).map(i => ({key: i.id, item: i}));
  if (v === 'tokens') return [];
  if (v === 'regras') return [...regrasPropostas().map(r => ({key: 'p:' + r.key, regra: {...r, status: 'proposta'}})),
    ...regrasAtivas().map(r => ({key: 'a:' + (r.proj || 'todos') + '/' + r.id, regra: {...r, status: 'ativa', key: (r.proj || 'todos') + '/' + r.id}}))];
  if (v === 'agentes') return projAtual() ? PAPEIS.map(p => ({key: 'papel-' + p, papel: p})) : [];
  if (v === 'memoria') return [...handoffsVisiveis().map(h => ({key: h._key, hand: h})), ...paginasVisiveis().map(pg => ({key: pg._key, pag: pg}))];
  let l = v === 'fila' ? filaOrdenada().filter(visivel) : S.data.prds.filter(p => visivel(p) && p.status === v);
  if (v === 'rodando') l = l.concat(S.data.prds.filter(p => visivel(p) && p.status === 'espera'));
  return l.map(p => ({key: p.key, prd: p}));
}
function contagem(v) {
  if (!S.data || v === 'tokens' || v === 'agentes') return '';
  if (v === 'memoria') return handoffsVisiveis().filter(h => h.status === 'aberto').length || '';
  if (v === 'inbox') return S.data.inbox.filter(visivelItem).length;
  if (v === 'regras') return regrasPropostas().length || '';
  if (v === 'rodando') return S.data.prds.filter(p => visivel(p) && (p.status === 'rodando' || p.status === 'espera')).length;
  return S.data.prds.filter(p => visivel(p) && p.status === v).length;
}
const tagProj = nome => S.proj === 'todos' && nome ? `<span class="tag">${esc(nome)}</span>` : '';
function linhaInbox(i) {
  const p = i.prd ? prd(i.prd) : null;
  if (i.tipo === 'pend' && p) return {ico: ICO.espera, t: `${tagProj(p.proj)}<small>${esc(p.id)}</small>${esc(p.pendencia?.rotulo || 'Esperando você')}`, s: esc(p.pendencia?.pergunta || ''), w: ha(i.t)};
  if (i.tipo === 'pr' && p) return {ico: ICO.revisar, t: `${tagProj(p.proj)}<small>${esc(p.id)}</small>Pronto para revisão`, s: esc(p.titulo), w: ha(i.t)};
  if (i.tipo === 'regra') { const r = regraDaInbox(i); return {ico: ICO.proposta, t: `${tagProj(i.proj)}Regra proposta`, s: esc(r?.texto || ''), w: ha(i.t)}; }
  if (i.motivo === 'esperando merge') return {ico: ICO.revisar, t: 'Nada para rodar: esperando merge', s: esc(textoBloqueados(i.bloqueados)), w: ha(i.t)};
  return {ico: ICO.fim, t: 'Turno terminado', s: `${(i.prs || []).length} PR(s) · ${(i.estacionados || []).length} esperando você${i.motivo ? ' · ' + esc(i.motivo) : ''}`, w: ha(i.t)};
}
function ultimoSpan(p) { return [...p.spans].reverse().find(s => s.harness !== 'espera'); }
function linhaPrd(p) {
  const a = ultimoSpan(p);
  const s = p.status === 'rodando' ? (a ? `${esc(a.nome)}${a.sub && a.sub !== a.papel ? ' · ' + esc(a.sub) : ''} · ${esc(a.papel)}` : 'começando')
    : p.status === 'espera' ? esc(p.pendencia?.pergunta || '') : p.status === 'revisar' ? `${p.tarefas.length} tarefas · ${p.spans.filter(x => x.harness !== 'espera').length} sessões`
    : p.status === 'rascunho' ? (p.checagem.erros.length ? `${p.checagem.erros.length} pendência(s) na regra de pronto` : 'passa na regra de pronto')
    : p.bloqueio ? `<span class="bloq">${esc(p.bloqueio)}</span>`
    : `${esc(p.tipo)} · ${esc(p.tamanho)}${p.respostas.length ? ' · volta com a sua resposta' : ''}`;
  return {ico: ICO[p.status] || ICO.fila, t: `${tagProj(p.proj)}<small>${esc(p.id)}</small>${esc(p.titulo)}`, s, w: p.status === 'rodando' && p.ativa ? esc(p.ativa) : ''};
}
function linhaRegra(r) {
  const escopo = r.proj ? tagProj(r.proj) : '<span class="tag">todos</span>';
  return {ico: ICO[r.status === 'proposta' ? 'proposta' : 'ativa'], t: `${escopo}<small>${esc(r.id)}</small>${r.status === 'proposta' ? 'Proposta' : `evitou ${r.evitadas} parada${r.evitadas === 1 ? '' : 's'}`}`, s: esc(r.texto), w: ''};
}
function linhaHand(h) {
  return {ico: h.status === 'aberto' ? ICO.hAberto : ICO.hConsumido, t: `${tagProj(h._proj)}<small>${esc(h.id)}</small>${esc(HAR[h.de]?.nome || h.de)} → ${esc(HAR[h.para]?.nome || h.para)}`,
    s: `${esc(h.prd)} ${esc(h.tarefa || '')} · ${esc(h.motivo)}${h.status === 'aberto' ? ' · aguardando a próxima sessão' : ''}`, w: ha(h.criado)};
}
function linhaPag(pg) {
  const primeira = (pg.texto.split('\n').find(l => /^\s*[-*] /.test(l)) || '').replace(/^\s*[-*] /, '');
  return {ico: ICO.pagina, t: `${tagProj(pg._proj)}${esc(pg.titulo)}`, s: pg.linhas ? esc(primeira) : 'vazia por enquanto', w: ha(pg.atualizada)};
}
function linhaPapel(papel) {
  const a = S.agentes[projAtual()]?.papeis?.[papel];
  if (!a) return {ico: ICO.papel, t: esc(papel), s: 'carregando…', w: ''};
  return {ico: ICO.papel, t: esc(papel), s: `${esc(HAR[a.harness]?.nome || a.harness)} · ${esc(a.modelo)}${a.fallback ? ' · fallback ' + esc(HAR[a.fallback.harness]?.nome || '') : ''} · ${a.regras} regra${a.regras === 1 ? '' : 's'}`, w: ''};
}

/* ---------- render ---------- */
const VAZIO = {inbox: '<b>Nada esperando você</b>Quando um PRD estacionar, um PR ficar pronto ou uma regra for proposta, aparece aqui.', rodando: '<b>Nada rodando</b>Use Rodar turno (⌘K) para começar pela fila.', fila: '<b>Fila vazia</b>Ponha um rascunho na fila ou responda uma pendência.', revisar: '<b>Nada para revisar</b>', rascunho: '<b>Sem rascunhos</b>Escreva um PRD com /prd no Claude Code.', regras: '<b>Nenhuma regra ainda</b>Elas nascem das suas respostas às pendências.', memoria: '<b>Memória vazia</b>Ela se forma sozinha a partir das sessões.', agentes: '<b>Nenhum projeto</b>Rode jig init num repositório.'};

function pendenciasDe(nome) { return (S.data?.inbox || []).filter(i => i.tipo !== 'fim' && (nome === 'todos' || i.proj === nome)).length; }
function definir(el, chave, html) { if (S.ultimo[chave] !== html) { S.ultimo[chave] = html; el.innerHTML = html; } }

function render(tudo) {
  if (!S.data) {
    $('detail').innerHTML = `<div class="dwrap"><div class="empty"><b>${S.conexao === 'offline' ? 'Sem conexão com o jig painel' : S.conexao === 'token' ? 'Recarregue a página' : 'Carregando…'}</b>${S.conexao === 'offline' ? 'Confira se o jig painel está rodando neste computador.' : S.conexao === 'token' ? 'O painel foi reiniciado e esta página ficou com o token antigo.' : ''}</div></div>`;
    $('conexao').innerHTML = S.conexao === 'offline' ? '<span class="offline">sem conexão com o jig painel</span>' : 'conectando…';
    return;
  }
  if (!projetos().length && !S.data.inbox.length) {
    VAZIO.inbox = '<b>Nenhum projeto registrado</b>Rode <code>jig init</code> na raiz de um repositório e escreva um PRD com /prd no Claude Code.';
  }
  const opts = [['todos', 'Todos os projetos'], ...projetos().map(p => [p.nome, p.nome])];
  const novoSel = opts.map(([k, r]) => `<option value="${esc(k)}" ${S.proj === k ? 'selected' : ''}>${esc(r)}${pendenciasDe(k) ? ` (${pendenciasDe(k)})` : ''}</option>`).join('');
  if (S.ultimo.proj !== novoSel && document.activeElement !== $('proj')) { S.ultimo.proj = novoSel; $('proj').innerHTML = novoSel; }
  definir($('navs'), 'navs', VIEWS.map(([k, rot], i) => {
    const n = contagem(k), hot = (k === 'inbox' && S.data.inbox.some(x => visivelItem(x) && !S.lidos.has(x.id))) || (k === 'regras' && n);
    return `<button class="nav ${S.view === k ? 'on' : ''}" data-v="${k}" title="${rot} (${i + 1})">${NAVICO[k]}<span class="lbl">${rot}</span><span class="n ${hot ? 'hot' : ''}">${n || ''}</span></button>`;
  }).join(''));
  const t = S.data.turno;
  $('turno').className = 'turno' + (t.estado !== 'parado' ? ' on' : '');
  $('turnoTxt').textContent = t.estado === 'rodando' ? 'Turno rodando' : t.estado === 'parando' ? 'Parando…' : 'Turno parado';
  $('turnoSub').textContent = t.estado !== 'parado' ? (t.prd ? `${t.projeto} · ${t.prd} · ${t.tarefa || 'spec'}` : 'escolhendo o próximo') : `${filaOrdenada().length} na fila, todos os projetos`;
  definir($('turnoBtns'), 'turnoBtns', t.estado !== 'parado' ? `<button class="btn warn" data-acao="parar" ${t.estado === 'parando' ? 'disabled' : ''}>${t.estado === 'parando' ? 'Parada pedida' : 'Parar'}</button>` : `<button class="btn pri" data-acao="rodar">Rodar turno</button>`);
  $('conexao').innerHTML = S.conexao === 'ok' ? 'conectado · só nesta máquina' : S.conexao === 'token' ? '<span class="offline">o painel reiniciou: recarregue a página</span>' : S.conexao === 'offline' ? '<span class="offline">sem conexão com o jig painel</span>' : 'conectando…';
  $('avisos').hidden = !('Notification' in window) || Notification.permission !== 'default';

  const titulo = VIEWS.find(v => v[0] === S.view)[1];
  const extra = S.view === 'fila' && t.estado === 'parado' && filaOrdenada().length ? '<button class="btn pri" data-acao="rodar">Rodar turno</button>'
    : S.view === 'inbox' ? '<small>o que pede você</small>' : S.view === 'memoria' ? '<small>handoffs e páginas</small>' : S.view === 'agentes' ? `<small>${esc(projAtual() || '')}</small>` : S.view === 'fila' ? '<small>um turno, todos os projetos</small>' : '';
  definir($('lhead'), 'lhead', `<h2>${titulo}</h2>${extra}`);
  const itens = itensDaVista();
  if (S.view !== 'tokens' && !itens.some(x => x.key === S.sel) && innerWidth > 760) { S.sel = itens[0]?.key || null; S.selSpan = null; }
  const rows = S.view === 'tokens' ? '' : itens.length ? itens.map(x => {
      const l = x.item ? linhaInbox(x.item) : x.regra ? linhaRegra(x.regra) : x.papel ? linhaPapel(x.papel) : x.hand ? linhaHand(x.hand) : x.pag ? linhaPag(x.pag) : linhaPrd(x.prd);
      const q = S.view === 'fila' ? `<span class="qbtns"><button data-mover="${esc(x.key)}" data-dir="-1" aria-label="Subir">↑</button><button data-mover="${esc(x.key)}" data-dir="1" aria-label="Descer">↓</button></span>` : `<span class="w">${l.w}</span>`;
      return `<div class="row ${S.sel === x.key ? 'sel' : ''} ${x.item && !S.lidos.has(x.item.id) ? 'unread' : ''}" role="option" tabindex="-1" aria-selected="${S.sel === x.key}" data-k="${esc(x.key)}">${l.ico}<div><div class="t">${l.t}</div><div class="s">${l.s}</div></div>${q}</div>`;
    }).join('') : `<div class="empty">${VAZIO[S.view] || ''}</div>`;
  definir($('rows'), 'rows', rows);

  const ativo = document.activeElement;
  const digitando = ativo && $('detail').contains(ativo) && /TEXTAREA|INPUT|SELECT/.test(ativo.tagName);
  if (!digitando || tudo === 'forcar') {
    const html = `<div class="dwrap">${detalhe()}</div>`;
    if (S.ultimo.detail !== html || tudo === 'forcar') {
      const log = document.querySelector('.log'), noFim = log && log.scrollTop + log.clientHeight >= log.scrollHeight - 8, rolagem = $('detail').scrollTop;
      S.ultimo.detail = html; $('detail').innerHTML = html; $('detail').scrollTop = rolagem;
      const novo = document.querySelector('.log'); if (novo && (noFim || !log)) novo.scrollTop = novo.scrollHeight;
    }
  }
  $('app').classList.toggle('aberto', !!S.aberto);
  $('app').classList.toggle('tok', S.view === 'tokens');
}

function bannerConexao() {
  if (S.conexao === 'offline') return '<div class="warnbox">Sem conexão com o <code>jig painel</code>: mostrando o último retrato. Confira se ele continua rodando neste computador; o turno não depende do painel.</div>';
  if (S.conexao === 'token') return '<div class="warnbox">O painel foi reiniciado e esta página ficou com o token antigo. Recarregue a página.</div>';
  return '';
}
function detalhe() {
  const back = '<button class="back" data-acao="voltar">← Voltar</button>' + bannerConexao();
  if (S.view === 'tokens') return back + vistaTokens();
  if (!S.sel) return back + '<div class="empty"><b>Nada selecionado</b>Escolha um item na lista.</div>';
  const item = S.data.inbox.find(i => i.id === S.sel);
  if (item) {
    S.lidos.add(item.id);
    if (item.tipo === 'pend') { const p = prd(item.prd); return back + (p ? vistaPend(p) : ''); }
    if (item.tipo === 'regra') { const r = regraDaInbox(item); return back + (r ? vistaRegra({...r, status: 'proposta'}, 'Inbox') : '<div class="empty">Carregando…</div>'); }
    if (item.tipo === 'pr') {
      const p = prd(item.prd); if (!p) return back;
      const url = linkSeguro(p.pr);
      return back + vistaPrd(p, `<div class="send" style="margin:0 0 16px">${url ? `<a class="btn pri" style="display:inline-flex;align-items:center;text-decoration:none" href="${esc(url)}" target="_blank" rel="noopener noreferrer">Abrir o PR no GitHub</a>` : ''}<button class="btn" data-visto="${esc(item.id)}">Marcar como visto</button><span>o merge continua no GitHub</span></div>`, 'Inbox');
    }
    if (item.motivo === 'esperando merge') {
      const deps = [...new Map((item.bloqueados || []).filter(b => b.dep).map(b => [b.prd.split('/')[0] + '/' + b.dep, b])).values()];
      const links = deps.map(b => { const proj = b.prd.split('/')[0], url = prDaDependencia(proj, b.dep); return url ? `<a class="btn" href="${esc(url)}" target="_blank" rel="noopener noreferrer">Abrir o PR de ${esc(b.dep)}</a>` : ''; }).join(' ');
      return back + `<div class="crumbs">Inbox</div><h1 class="dtitle">Nada para rodar: esperando merge</h1><p class="ctx">O turno começou, mas todos os PRDs prontos dependem de PRs que ainda não sofreram merge: ${esc(textoBloqueados(item.bloqueados))}. Faça o merge e rode o turno de novo.</p><p>${links}</p><button class="btn" data-visto="${esc(item.id)}">Marcar como visto</button>`;
    }
    return back + `<div class="crumbs">Inbox</div><h1 class="dtitle">Turno terminado</h1><p class="ctx">${(item.prs || []).length} PR(s) para revisar e ${(item.estacionados || []).length} esperando você${item.motivo ? ` · ${esc(item.motivo)}` : ''}.</p><button class="btn" data-visto="${esc(item.id)}">Marcar como visto</button>`;
  }
  if (S.view === 'regras') { const x = itensDaVista().find(i => i.key === S.sel); return back + (x ? vistaRegra(x.regra, 'Regras aprendidas') : ''); }
  if (S.view === 'agentes') return back + vistaAgente(S.sel.replace('papel-', ''));
  if (S.view === 'memoria') {
    const h = handoffsVisiveis().find(x => x._key === S.sel); if (h) return back + vistaHandoff(h);
    const pg = paginasVisiveis().find(x => x._key === S.sel); return back + (pg ? vistaPagina(pg) : '');
  }
  const p = prd(S.sel); if (!p) return back;
  if (p.status === 'rascunho') return back + vistaRascunho(p);
  if (p.status === 'espera') return back + vistaPend(p, VIEWS.find(v => v[0] === S.view)[1]);
  return back + vistaPrd(p, '', VIEWS.find(v => v[0] === S.view)[1]);
}

const ST = {rodando: ['rodando', 'Rodando'], espera: ['espera', 'Esperando você'], fila: ['fila', 'Na fila'], revisar: ['revisar', 'PR pronto'], rascunho: ['rascunho', 'Rascunho']};
function cabecalho(p, secao) {
  const st = ST[p.status] || ['fila', p.status], url = linkSeguro(p.pr);
  return `<div class="crumbs">${esc(secao)} · ${esc(p.proj)} · ${esc(p.id)}</div><h1 class="dtitle">${esc(p.titulo)}</h1>
    <div class="meta"><span class="pill">${ICO[st[0]]}${st[1]}</span><span class="pill">${esc(p.proj)}</span><span class="pill">${esc(p.tipo)}</span><span class="pill">${esc(p.tamanho)}</span>${url ? `<span class="pill"><a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(url.replace(/^https:\/\/github\.com\//, ''))}</a></span>` : ''}</div>
    ${p.erro_estado ? `<div class="warnbox">${esc(p.erro_estado)}</div>` : ''}${p.bloqueio ? blocoBloqueio(p) : ''}`;
}
// o PR de que um PRD depende (mesmo projeto), para o atalho "abrir o PR"
function prDaDependencia(proj, dep) { const d = dep && prd(`${proj}/${dep}`); return d ? linkSeguro(d.pr) : ''; }
function blocoBloqueio(p) {
  const url = prDaDependencia(p.proj, p.bloqueio_dep);
  return `<div class="warnbox"><b>Não roda ainda:</b> ${esc(p.bloqueio)}. O turno pula este PRD até o merge.${url ? ` <a href="${esc(url)}" target="_blank" rel="noopener noreferrer">Abrir o PR de ${esc(p.bloqueio_dep)}</a>` : ''}</div>`;
}
function textoBloqueados(lista) {
  const por = {};
  for (const b of lista || []) { const id = b.prd.split('/').pop(); (por[b.dep || b.motivo] = por[b.dep || b.motivo] || []).push(id); }
  return Object.entries(por).map(([dep, ids]) => {
    const l = ids.length === 1 ? ids[0] : ids.slice(0, -1).join(', ') + ' e ' + ids[ids.length - 1];
    return /^PRD-/.test(dep) ? `${l} ${ids.length === 1 ? 'espera' : 'esperam'} o merge do PR de ${dep}` : `${l}: ${dep}`;
  }).join('; ');
}
function estatisticas(p) {
  const vivo = p.spans.filter(s => s.harness !== 'espera' && s._fim === null && s.res === 'rodando').reduce((a, s) => a + (agora() - s._ini), 0);
  const tempo = (p.minutos_agente || 0) + vivo;
  const tokens = p.tokens.map(t => `<div class="pm" title="entrada ${kfmt(t.entrada)} · cache ${kfmt(t.cache)} · saída ${kfmt(t.saida)}"><i style="background:${corDe(t.harness)}"></i><span>${esc(t.modelo)}</span><b>${kfmt(t.total)}</b></div>`).join('');
  return `<div class="stats"><div class="stat"><b>${p.tarefas.filter(t => t.feita).length}/${p.tarefas.length || '—'}</b><span>tarefas</span></div>
    <div class="stat"><span>tokens por modelo</span>${tokens || '<div class="pm"><span>—</span></div>'}</div>
    <div class="stat"><b>${dur(tempo)}</b><span>de agente</span></div><div class="stat"><b>${p.rodadas_extras}</b><span>rodadas extras</span></div></div>`;
}
function cascata(p) {
  if (!p.spans.length) return '<div class="empty">Ainda não rodou.</div>';
  const now = agora();
  const fimDe = s => s._fim ?? ((s.res === 'rodando' || s.res === 'espera') ? now : s._ini);
  const ini = Math.min(...p.spans.map(s => s._ini)), fim = Math.max(...p.spans.map(fimDe), ini + 1);
  const total = Math.max(fim - ini, 1), pos = m => ((m - ini) / total) * 100;
  const passo = total > 2880 ? 720 : total > 720 ? 180 : total > 240 ? 60 : total > 120 ? 30 : total > 50 ? 15 : total > 20 ? 5 : 2;
  const ticks = []; for (let m = Math.ceil(ini / passo) * passo; m <= fim; m += passo) ticks.push(m);
  if (!S.selSpan || !p.spans.some(s => s.id === S.selSpan)) S.selSpan = p.spans[p.spans.length - 1].id;
  carregarLog(S.selSpan);
  return `<div class="trace" role="list"><div class="axis"><div></div><div>${ticks.map(m => `<span style="left:${pos(m)}%">${relogio(m)}</span>`).join('')}</div></div>
    ${p.spans.map(s => {
      const f = fimDe(s), w = Math.max(pos(f) - pos(s._ini), .6), cls = s.res;
      const lbl = s.res === 'espera' ? `esperando você · ${dur(f - s._ini)}` : `${dur(f - s._ini)}${s.tokens && s._fim !== null ? ' · ' + kfmt(s.tokens) : ''}${s.res === 'falhou' ? ' · falhou' : s.res === 'erro' ? ' · erro do harness' : ''}`;
      const ladoDir = pos(s._ini) + w < 72, dentro = !ladoDir && (s.res === 'espera' || w > 30);
      return `<button class="span ${S.selSpan === s.id ? 'sel' : ''}" data-span="${esc(s.id)}" role="listitem"${s.motivo ? ` title="${esc('Motivo: ' + s.motivo)}"` : ''}><span class="lb"><b>${esc(s.nome)}${s.sub ? ` <small style="font-weight:500;color:var(--mute)">${esc(s.sub)}</small>` : ''}</b><small>${esc(s.papel)}${s.harness !== 'espera' ? ' · ' + esc(HAR[s.harness]?.nome || s.harness) : ''}</small></span>
        <span class="tr"><i class="bar ${cls}" style="--c:${corDe(s.harness)};left:${pos(s._ini)}%;width:${w}%"></i><span class="bl ${dentro ? 'in' : ''}" style="${ladoDir ? `left:calc(${pos(s._ini) + w}% + 6px)` : dentro ? `left:calc(${pos(s._ini)}% + 8px)` : `right:calc(${100 - pos(s._ini)}% + 6px)`}">${lbl}</span></span></button>`;
    }).join('')}</div>
    <div class="legend"><span><i style="background:var(--claude)"></i>Claude Code</span><span><i style="background:var(--gemini)"></i>OpenCode</span><span><i style="background:var(--wait)"></i>esperando você</span><span><i style="box-shadow:inset 0 0 0 1.5px var(--bad)"></i>rodada que falhou ou erro do harness</span></div>`;
}
function classeLog(l) {
  if (l.ok === false || /recusad|falharam|reprovad|bloqueio|erro|não alterou/i.test(l.texto)) return 'f';
  if (/aprovad|verificações ok/i.test(l.texto)) return 'k';
  return '';
}
// uma linha do log: a fala do agente em destaque, os comandos compactos, o veredito com o motivo
function linhaLog(l, s) {
  const hora = `<time>${l.hora ? relogio(tmin(l.hora)) : ''}</time>`;
  if (l.tipo === 'fala') return `<div class="fala" style="--c:${corDe(s.harness)}">${hora}<p>${esc(l.texto)}</p></div>`;
  if (l.tipo === 'veredito') {
    const ok = l.resultado === 'aprovado', quem = l.papel && l.papel !== s.papel ? `${esc(l.papel)}: ` : '';
    return `<div class="ver ${ok ? 'k' : 'f'}">${hora}<p><b>${quem}${esc(l.resultado || 'veredito')}</b>${l.motivo ? ` · ${esc(l.motivo)}` : ''}</p></div>`;
  }
  if (S.soFala && classeLog(l) !== 'f') return '';  // só a fala: fica a fala, os vereditos e o que falhou
  return `<div class="cmd">${hora}<span class="${classeLog(l)}">${esc(l.texto)}</span></div>`;
}
function logDoSpan(p) {
  const s = p.spans.find(x => x.id === S.selSpan); if (!s) return '';
  const cab = `<h3><span>Sessão: ${esc(s.nome)}${s.sub ? ' · ' + esc(s.sub) : ''} (${esc(s.papel)}${s.modelo ? ' · ' + esc(HAR[s.harness]?.nome || '') + ' · ' + esc(s.modelo) : ''})</span><span>${s._fim === null && s.res === 'rodando' ? 'ao vivo' : ''}</span></h3>`;
  if (s.res === 'espera') return cab + `<div class="log"><div><time>${relogio(s._ini)}</time><span>${esc(s.texto || 'esperando você')}</span></div></div>`;
  const linhas = S.logs[s.id];
  const motivo = s.motivo && s.res === 'falhou' ? `<div class="motivo"><b>Por que falhou</b>${esc(s.motivo)}</div>` : '';
  const filtro = `<button class="btn mini" data-sofala>${S.soFala ? 'Mostrar comandos' : 'Só a fala'}</button>`;
  return cab.replace('</span></h3>', `</span> ${filtro}</h3>`) + motivo + `<div class="log">${linhas === undefined || (linhas.length === 0 && s._fim !== null) ? '<div><time></time><span>carregando…</span></div>' : linhas.length ? linhas.map(l => linhaLog(l, s)).join('') : '<div><time></time><span>começando…</span></div>'}</div>`;
}
function blocoHarness(p) {
  if (!['rodando', 'espera', 'fila'].includes(p.status)) return '';
  const h = p.harness.developer, aberto = p.handoffs_abertos.find(x => x.papel === 'developer'), pendente = p.troca_pendente.find(x => x.papel === 'developer');
  const sub = pendente ? `Troca pedida para o ${esc(HAR[pendente.para]?.nome || pendente.para)}: vale a partir da próxima sessão.` : aberto ? `Handoff ${esc(aberto.id)} pronto para a próxima sessão.` : 'Ao trocar, o Jig monta um handoff com o feito, as falhas, os próximos passos e o diff.';
  return `<div class="harbox"><div><b>Developer neste PRD:</b> <i class="dotm" style="background:${corDe(h.harness)}"></i>${esc(HAR[h.harness]?.nome || h.harness)} · ${esc(h.modelo)}${h.trocado ? ' <span class="tag">trocado</span>' : ''}
    <div class="sb">${sub}</div></div>
    <button class="btn" data-trocar="${esc(p.key)}" ${h.pode_trocar ? '' : `disabled title="Configure o fallback do developer ou [harness.${esc(h.outro)}] no .jig/config.toml"`}>Trocar para ${esc(HAR[h.outro]?.nome || h.outro)}</button></div>`;
}
function suasDecisoes(p) {
  if (!p.respostas.length) return '';
  return '<h3><span>Suas decisões</span></h3>' + p.respostas.map(r => `<div class="decis"><b>${r.em ? relogio(tmin(r.em)) : ''} · ${esc(r.alvo)}:</b> ${esc(r.rotulo)}${r.texto ? ' · “' + esc(r.texto) + '”' : ''}</div>`).join('');
}
function vistaPrd(p, topo, secao) {
  return cabecalho(p, secao) + topo + blocoHarness(p) + estatisticas(p) + '<h3><span>Execução</span></h3>' + cascata(p) + logDoSpan(p) + suasDecisoes(p);
}
function vistaPend(p, secao = 'Inbox') {
  const pend = p.pendencia;
  if (!pend) return vistaPrd(p, '', secao);
  const opcoes = pend.acoes.filter(a => !a.comando), comandos = pend.acoes.filter(a => a.comando);
  const r = S.rasc[p.key] || {}, op = r.op || pend.sugestao || opcoes[0]?.id, sel = opcoes.find(o => o.id === op) || opcoes[0];
  const texto = r.texto !== undefined ? r.texto : (sel?.sugerido || '');
  const terminal = `jig responder ${p.proj}/${p.id}${sel?.texto ? ' "…"' : ' --acao ' + (sel?.id || '')}`;
  return cabecalho(p, secao) + `<p class="q">${esc(pend.pergunta)}</p><p class="ctx">${esc(pend.contexto)}</p>
    ${pend.parecer ? `<details class="parecer" data-par="${esc(p.key)}" ${S.parAberto.has(p.key) ? 'open' : ''}><summary>Parecer do advisor</summary><pre>${esc(pend.parecer)}</pre></details>` : ''}
    <form data-resp="${esc(p.key)}"><div class="opts" role="radiogroup" aria-label="O que o Jig faz agora">${opcoes.map((o, i) => `<label class="opt"><input type="radio" name="op" value="${esc(o.id)}" ${o.id === sel?.id ? 'checked' : ''}><b>${esc(o.rotulo)}${o.id === pend.sugestao ? '<em>sugerida</em>' : ''}</b><kbd>${i + 1}</kbd><small>${esc(o.descricao)}</small></label>`).join('')}</div>
    ${sel?.texto ? `<textarea name="texto" placeholder="Sua orientação para os agentes" aria-label="Sua resposta">${esc(texto)}</textarea>` : ''}
    ${S.erro ? `<p class="err">${esc(S.erro)}</p>` : ''}
    <div class="send"><button class="btn pri" type="submit" ${S.ocupado ? 'disabled' : ''}>Enviar <kbd style="color:inherit;background:transparent;border-color:currentColor">⌘↵</kbd></button><span>no terminal: ${esc(terminal)}</span></div>
    ${comandos.map(c => `<p class="ro">${esc(c.rotulo)}: rode <code>${esc(c.comando)}</code> no terminal. ${esc(c.descricao)}</p>`).join('')}</form>
    <h3><span>Onde parou</span></h3>${cascata(p)}${logDoSpan(p)}`;
}
function vistaRegra(r, secao) {
  const pasta = projetos().find(x => x.nome === r.proj)?.id || r.proj, arquivo = r.proj ? `~/.jig/projetos/${esc(pasta)}/regras.md` : '~/.jig/regras.md';
  if (r.status === 'proposta') {
    const k = 'regra-' + r.key;
    const d = S.rasc[k] || (S.rasc[k] = {texto: r.texto, escopo: r.escopo === 'global' ? 'global' : 'projeto', papeis: [...r.papeis]});
    return `<div class="crumbs">${esc(secao)} · regra ${esc(r.id)}</div><h1 class="dtitle">Regra proposta</h1>
      <p class="ctx">${r.motivo === 'armadilha' ? 'Tirada de uma armadilha que se repetiu em mais de um PRD.' : 'Tirada da sua resposta.'} Aprovada, ela passa a ir para os papéis marcados em todas as próximas sessões. Assim a mesma pergunta não volta para a sua Inbox.</p>
      ${r.resposta ? `<div class="decis"><b>${esc(r.origem)}:</b> “${esc(r.resposta)}”</div>` : `<div class="decis"><b>origem:</b> ${esc(r.origem)}</div>`}
      <form data-regra="${esc(r.key)}"><textarea name="regra" aria-label="Texto da regra">${esc(d.texto)}</textarea>
      <fieldset class="fs"><legend>Vale para</legend><div class="chk"><label><input type="radio" name="escopo" value="projeto" ${d.escopo === 'projeto' ? 'checked' : ''}>só ${esc(r.proj)}</label><label><input type="radio" name="escopo" value="global" ${d.escopo === 'global' ? 'checked' : ''}>todos os projetos</label></div></fieldset>
      <fieldset class="fs"><legend>Papéis que recebem</legend><div class="chk">${PAPEIS.map(p => `<label><input type="checkbox" name="papel" value="${p}" ${d.papeis.includes(p) ? 'checked' : ''}>${p}</label>`).join('')}</div></fieldset>
      ${S.erro ? `<p class="err">${esc(S.erro)}</p>` : ''}
      <div class="send"><button class="btn pri" type="submit" ${S.ocupado ? 'disabled' : ''}>Aprovar regra <kbd style="color:inherit;background:transparent;border-color:currentColor">⌘↵</kbd></button><button class="btn" type="button" data-descartar="${esc(r.key)}">Descartar</button><span>grava em ${d.escopo === 'global' ? '~/.jig/regras.md' : arquivo}</span></div></form>`;
  }
  const excesso = (S.regras?.excesso || []).filter(x => !r.proj || x.proj === r.proj).filter(x => r.papeis.includes(x.papel));
  return `<div class="crumbs">${esc(secao)} · regra ${esc(r.id)}</div><h1 class="dtitle">Regra ${esc(r.id)}</h1>
    ${excesso.map(x => `<div class="warnbox">${esc(x.proj)} tem ${x.n} regras ativas para o ${esc(x.papel)} (limite ~${x.limite}). Instruções longas derrubam a aderência dos modelos: consolide em ${esc(x.arquivo)}.</div>`).join('')}
    <div class="regra"><p class="txt">${esc(r.texto)}</p><p class="orig">${esc(r.origem)}</p></div>
    <div class="stats"><div class="stat"><b>${r.evitadas}</b><span>paradas evitadas</span></div><div class="stat"><b>${r.sessoes}</b><span>sessões que receberam</span></div><div class="stat"><b>${esc(r.proj || 'todos')}</b><span>escopo</span></div><div class="stat"><b>${r.papeis.length}</b><span>${esc(r.papeis.join(', '))}</span></div></div>
    <p class="ro">Para editar ou desativar, mude o arquivo ${esc(r.arquivo || arquivo)}. Regras novas só entram com a sua aprovação.</p>`;
}
function vistaAgente(papel) {
  const pj = projAtual(), dados = S.agentes[pj], a = dados?.papeis?.[papel];
  if (!a) return `<div class="empty"><b>Carregando…</b></div>`;
  const camada = c => {
    if (c.chave === 'tarefa') return '';
    const origem = c.chave === 'processo' ? 'fixo, no código do Jig' : c.chave === 'regras' ? `${a.regras} ativa${a.regras === 1 ? '' : 's'}` : c.chave === 'memoria' ? `injetada pelo Jig · ${a.memoria_tokens} tokens agora` : c.origem;
    return `<div class="layer"><header><b>${esc(c.nome)}</b><code>${esc(origem)}</code></header>${c.texto ? `<pre>${esc(c.texto)}</pre>` : `<div class="vazio">${c.chave === 'globais' || c.chave === 'projeto' ? 'Vazio (crie o arquivo para preencher).' : 'Nada por enquanto.'}</div>`}</div>`;
  };
  return `<div class="crumbs">Agentes · ${esc(pj)}${S.proj === 'todos' ? ' (escolha o projeto no topo da barra lateral)' : ''}</div><h1 class="dtitle">${esc(papel)}</h1>
    <div class="meta"><span class="pill"><i style="width:8px;height:8px;border-radius:50%;background:${corDe(a.harness)};display:inline-block"></i>${esc(HAR[a.harness]?.nome || a.harness)}${a.provedor ? ' · ' + esc(a.provedor) : ''}</span><span class="pill">modelo ${esc(a.modelo)}</span>${a.fallback ? `<span class="pill">fallback: ${esc(HAR[a.fallback.harness]?.nome || '')}${a.fallback.provedor ? ' · ' + esc(a.fallback.provedor) : ''} · ${esc(a.fallback.modelo)}</span>` : '<span class="pill">sem fallback</span>'}${skillsPill(a)}</div>
    ${a.camadas.map(camada).join('')}
    <details class="final" data-keep="final-${esc(papel)}" ${S.abertos.has('final-' + papel) ? 'open' : ''}><summary>Ver o prompt final que o ${esc(papel)} recebe</summary><pre>${esc(a.prompt)}</pre></details>
    <p class="ro">O painel só mostra. Para mudar, edite os arquivos indicados (pasta pessoal do projeto: ${esc(dados.pasta_pessoal)}); o modelo e o harness ficam em .jig/config.toml. Os agentes também leem o CLAUDE.md, o AGENTS.md e as skills do repositório.</p>`;
}
function vistaHandoff(h) {
  const lista = (tit, l) => (l || []).filter(Boolean).length ? `<div class="hsec"><h4>${tit}</h4><ul>${l.filter(Boolean).map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>` : '';
  const ent = h.entregue;
  return `<div class="crumbs">Memória · handoff ${esc(h.id)} · ${esc(h._proj)} · ${esc(h.prd)}</div><h1 class="dtitle hflow"><i class="dotm" style="background:${corDe(h.de)}"></i>${esc(HAR[h.de]?.nome || h.de)} → <i class="dotm" style="background:${corDe(h.para)}"></i>${esc(HAR[h.para]?.nome || h.para)}</h1>
    <div class="meta"><span class="pill">${h.status === 'aberto' ? ICO.hAberto + 'Aberto' : ICO.hConsumido + 'Entregue'}</span><span class="pill">${esc(h.motivo)}</span><span class="pill">${esc(h.papel)} · ${esc(h.tarefa || '-')}</span><span class="pill">${h.tamanho_tokens} tokens</span></div>
    <p class="ctx">${h.status === 'aberto' ? 'Será entregue uma única vez, no início da próxima sessão do ' + esc(h.papel) + ' neste PRD.' : ent ? `Entregue às ${relogio(tmin(ent.em))} na sessão ${esc(ent.sessao)} (${esc(HAR[ent.harness]?.nome || ent.harness)}). Não é injetado de novo.` : ''}</p>
    ${lista('Feito', h.feito)}${lista('Tentado e falhou', h.falhou)}${lista('Próximo passo', [h.proximo])}${lista('Arquivos tocados', h.arquivos)}
    ${h.diff_stat ? `<div class="hsec"><h4>Diff da tarefa (resumo)</h4><pre>${esc(h.diff_stat)}</pre></div>` : ''}${lista('Suas orientações', h.orientacoes)}
    <p class="ro">Montado pelo Jig a partir do estado, do git e do RESUMO de cada sessão, sem chamada extra de modelo. Fica em ${esc(S.memoria[h._proj]?.pasta || '')}/handoffs/${esc(h.id)}.json.</p>`;
}
function vistaPagina(pg) {
  return `<div class="crumbs">Memória · ${esc(pg._proj)}</div><h1 class="dtitle">${esc(pg.titulo)}</h1>
    <div class="meta">${pg.atualizada ? `<span class="pill">atualizada ${ha(pg.atualizada)} atrás</span>` : ''}<span class="pill">origem: ${esc(pg.origem)}</span><span class="pill">entra quando: ${esc(pg.gatilho)}</span></div>
    <div class="hsec"><pre>${esc(pg.texto || 'Vazia por enquanto.')}</pre></div>
    <p class="ro">Arquivo ${esc(pg.caminho)}: markdown comum, dá para editar à mão. Memória é contexto, não regra: o que se repete vira proposta de regra na Inbox.</p>`;
}
function vistaRascunho(p) {
  const e = p.checagem.erros, a = p.checagem.avisos;
  return cabecalho(p, 'Rascunhos') + (e.length
    ? `<p class="ctx">Ainda não passa na regra de pronto:</p><div class="decis">${e.map(c => `<div>• ${esc(c)}</div>`).join('')}${a.map(c => `<div>• aviso: ${esc(c)}</div>`).join('')}</div><p class="ctx" style="margin-top:12px">Complete no Claude Code com /prd ${esc(p.id)} e volte aqui.</p>`
    : `<p class="ctx">Passa na regra de pronto. Na fila, o Jig escreve a spec, o advisor revisa e as tarefas viram commits num PR em rascunho.</p>${a.length ? `<div class="decis">${a.map(c => `<div>• aviso: ${esc(c)}</div>`).join('')}</div><p></p>` : ''}<button class="btn pri" data-fila="${esc(p.key)}" ${S.ocupado ? 'disabled' : ''}>Pôr na fila</button>`);
}
const nSes = l => { const n = new Set(l.map(x => x.sid)).size; return `${n} sess${n === 1 ? 'ão' : 'ões'}`; };
const usd = v => v === null || v === undefined ? '—' : v > 0 && v < 0.01 ? '< US$ 0,01' : 'US$ ' + v.toLocaleString('pt-BR', {minimumFractionDigits: 2, maximumFractionDigits: 2});
const num = v => v.toLocaleString('pt-BR', {minimumFractionDigits: 2, maximumFractionDigits: 2});
const usdc = v => v >= 100 ? 'US$ ' + Math.round(v) : usd(v);
const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
const somaDias = (s, n) => { const d = new Date(s + 'T12:00'); d.setDate(d.getDate() + n); return iso(d); };
const diaCurto = s => { const [, m, d] = s.split('-'); return `${+d}/${+m}`; };
const PERIODOS = [['7', '7 dias'], ['30', '30 dias'], ['mes', 'Este mês'], ['tudo', 'Tudo'], ['custom', 'Período']];
function periodo() {
  const hoje = iso(new Date());
  if (S.tkPer === 'custom' && S.tkDe && S.tkAte) return S.tkDe <= S.tkAte ? [S.tkDe, S.tkAte] : [S.tkAte, S.tkDe];
  if (S.tkPer === 'mes') return [hoje.slice(0, 8) + '01', hoje];
  if (S.tkPer === 'tudo') return [(S.tokens?.sessoes || []).reduce((m, x) => x.dia < m ? x.dia : m, hoje), hoje];
  return [somaDias(hoje, -(+(S.tkPer === 'custom' ? 30 : S.tkPer || 7)) + 1), hoje];
}
function vistaTokens() {
  const t = S.tokens;
  if (!t) return '<div class="empty"><b>Carregando…</b></div>';
  S.tkSel = S.tkSel || new Set();
  const [de, ate] = periodo(), ndias = Math.round((new Date(ate + 'T12:00') - new Date(de + 'T12:00')) / 864e5) + 1;
  const doProj = x => S.proj === 'todos' || x.projeto === S.proj;
  const noPeriodo = (x, a, b) => x.dia >= a && x.dia <= b;
  const base = t.sessoes.filter(doProj);
  // PRDs do período (sem o filtro de seleção: é a lista onde você escolhe)
  const porPrd = {};
  for (const x of base.filter(x => noPeriodo(x, de, ate))) {
    const p = porPrd[x.prd] || (porPrd[x.prd] = {key: x.prd, projeto: x.projeto, id: x.prd.split('/')[1], titulo: t.prds[x.prd]?.titulo || '', status: t.prds[x.prd]?.status || '', prd: 0, exec: 0, sids: new Set()});
    p[x.fase === 'prd' ? 'prd' : 'exec'] += x.custo || 0; p.sids.add(x.sid);
  }
  for (const k of [...S.tkSel]) if (!porPrd[k]) S.tkSel.delete(k);
  const sel = S.tkSel.size ? x => S.tkSel.has(x.prd) : () => true;
  const ss = base.filter(x => noPeriodo(x, de, ate) && sel(x));
  const ant = base.filter(x => noPeriodo(x, somaDias(de, -ndias), somaDias(de, -1)) && sel(x));
  const temCusto = ss.some(x => x.custo !== null && x.custo !== undefined);
  const soma = (l, f) => l.filter(f || (() => true)).reduce((a, x) => a + (x.custo || 0), 0);
  const cTot = temCusto ? soma(ss) : null, cPrd = temCusto ? soma(ss, x => x.fase === 'prd') : null, cExec = temCusto ? cTot - cPrd : null, cAnt = soma(ant);
  const delta = temCusto && cAnt > 0 && !S.tkSel.size ? Math.round((cTot - cAnt) / cAnt * 100) : null;
  const nPrds = new Set(ss.map(x => x.prd)).size;
  // filtros
  const segs = PERIODOS.map(([k, r]) => `<button class="seg ${(S.tkPer || '7') === k ? 'on' : ''}" data-tkper="${k}">${r}</button>`).join('');
  const datas = (S.tkPer === 'custom') ? `<span class="tkdatas"><input type="date" data-tkde value="${de}" max="${iso(new Date())}"> até <input type="date" data-tkate value="${ate}" max="${iso(new Date())}"></span>` : '';
  const projs = ['todos', ...new Set(t.sessoes.map(x => x.projeto))];
  const filtros = `<div class="tkf"><div class="segs">${segs}</div>${datas}
    <select class="tksel" data-tkproj>${projs.map(p => `<option value="${esc(p)}" ${S.proj === p ? 'selected' : ''}>${p === 'todos' ? 'Todos os projetos' : esc(p)}</option>`).join('')}</select>
    ${S.tkSel.size ? `<button class="chip" data-tklimpar>${S.tkSel.size} PRD${S.tkSel.size > 1 ? 's' : ''} selecionado${S.tkSel.size > 1 ? 's' : ''} <span aria-hidden="true">✕</span></button>` : ''}</div>`;
  // KPIs
  const kpis = `<div class="kpis">
    <div class="kpi big"><span>Custo estimado</span><b>${usd(cTot)}</b><small>${delta === null ? `${nPrds} PRD${nPrds === 1 ? '' : 's'} · ${nSes(ss)}` : `<em class="${delta > 0 ? 'up' : 'down'}">${delta > 0 ? '▲' : '▼'} ${Math.abs(delta)}%</em> vs ${ndias} dias anteriores`}</small></div>
    <div class="kpi"><span><i class="lg spec"></i>Especificação · /prd</span><b>${usd(cPrd)}</b><small>${cTot ? Math.round(cPrd / cTot * 100) + '% do total' : nSes(ss.filter(x => x.fase === 'prd'))}</small></div>
    <div class="kpi"><span><i class="lg exec"></i>Execução</span><b>${usd(cExec)}</b><small>${cTot ? Math.round(cExec / cTot * 100) + '% do total' : nSes(ss.filter(x => x.fase !== 'prd'))}</small></div></div>`;
  // gráfico: um bloco por dia (ou semana, em períodos longos), /prd embaixo e execução em cima
  const semanal = ndias > 45, passo = semanal ? 7 : 1, blocos = [];
  for (let d = de; d <= ate; d = somaDias(d, passo)) blocos.push({ini: d, fim: semanal ? (somaDias(d, 6) > ate ? ate : somaDias(d, 6)) : d, prd: 0, exec: 0});
  for (const x of ss) { const b = blocos[Math.floor((new Date(x.dia + 'T12:00') - new Date(de + 'T12:00')) / 864e5 / passo)]; if (b) b[x.fase === 'prd' ? 'prd' : 'exec'] += x.custo || 0; }
  const max = Math.max(...blocos.map(b => b.prd + b.exec), 0.01), marca = Math.ceil(blocos.length / 6);
  const barras = blocos.map((b, i) => `<div class="cb" title="${semanal ? diaCurto(b.ini) + '–' + diaCurto(b.fim) : diaCurto(b.ini)} · ${usd(b.prd + b.exec)} (/prd ${usd(b.prd)} · execução ${usd(b.exec)})">
      <i class="exec" style="height:${b.exec / max * 100}%"></i><i class="spec" style="height:${b.prd / max * 100}%"></i>
      <span>${i % marca === 0 || i === blocos.length - 1 ? (semanal ? diaCurto(b.ini) : diaCurto(b.ini)) : ''}</span></div>`).join('');
  const grafico = `<div class="cchart"><div class="ctop"><span>Custo por ${semanal ? 'semana' : 'dia'}</span><span>máx. ${usd(max)}</span></div><div class="cbars" style="--n:${blocos.length}">${barras}</div></div>`;
  // PRDs: a lista também é o filtro (marque um ou vários)
  const lista = Object.values(porPrd).sort((a, b) => (b.prd + b.exec) - (a.prd + a.exec)), maxP = Math.max(...lista.map(p => p.prd + p.exec), 0.01);
  const linhasPrd = lista.map(p => {
    const on = S.tkSel.has(p.key), apagado = S.tkSel.size && !on, st = ST[p.status] || ['fila', p.status];
    return `<button class="prow ${on ? 'on' : ''} ${apagado ? 'off' : ''}" data-tkprd="${esc(p.key)}" aria-pressed="${on}">
      <span class="ck">${on ? '✓' : ''}</span>
      <span class="pinfo"><span class="pid">${esc(p.projeto)} · ${esc(p.id)} <span class="pst">${ICO[st[0]] || ''}${esc(st[1] || '')}</span></span><span class="ptit">${esc(p.titulo)}</span></span>
      <span class="pbar"><i class="spec" style="width:${p.prd / maxP * 100}%"></i><i class="exec" style="width:${p.exec / maxP * 100}%"></i></span>
      <span class="pval">${temCusto ? `<b>${usd(p.prd + p.exec)}</b><small>${p.prd ? num(p.prd) : '—'} + ${p.exec ? num(p.exec) : '—'}</small>` : `<b>${p.sids.size}</b><small>sess${p.sids.size === 1 ? 'ão' : 'ões'}</small>`}</span></button>`;
  }).join('');
  // modelos: tokens nunca somam modelos diferentes; uma linha por harness · modelo
  const porMod = {};
  for (const x of ss) {
    const m = porMod[x.harness + '|' + x.modelo] || (porMod[x.harness + '|' + x.modelo] = {harness: x.harness, modelo: x.modelo, entrada: 0, cache: 0, saida: 0, custo: null, sids: new Set()});
    m.entrada += x.entrada; m.cache += x.cache; m.saida += x.saida; if (x.custo !== null && x.custo !== undefined) m.custo = (m.custo || 0) + x.custo; m.sids.add(x.sid); m.sessoes = m.sids.size;
  }
  const mods = Object.values(porMod).sort((a, b) => (b.custo || 0) - (a.custo || 0) || (b.entrada + b.cache + b.saida) - (a.entrada + a.cache + a.saida));
  const linhasMod = mods.map(m => {
    const tot = m.entrada + m.cache + m.saida || 1;
    return `<div class="mrow"><span class="mnome"><i class="dotm" style="background:${corDe(m.harness)}"></i>${esc(m.modelo)}<small>${esc(HAR[m.harness]?.nome || m.harness)} · ${m.sessoes} sess${m.sessoes === 1 ? 'ão' : 'ões'}</small></span>
      <span class="mtok">${kfmt(tot)} tokens</span><span class="mix" title="entrada ${kfmt(m.entrada)} · cache ${kfmt(m.cache)} · saída ${kfmt(m.saida)}"><i class="in" style="width:${m.entrada / tot * 100}%"></i><i class="ca" style="width:${m.cache / tot * 100}%"></i><i class="out" style="width:${m.saida / tot * 100}%"></i></span>
      <span class="mval">${usd(m.custo)}</span></div>`;
  }).join('');
  const c = t.custo || {}, avisoCusto = c.erro ? `<div class="warnbox">Custo indisponível agora: ${esc(c.erro)}</div>`
    : !c.disponivel ? `<div class="warnbox">${esc(c.dica || 'Sem o tokscale, a página mostra só os tokens.')} Sem ele, aparecem só os tokens.</div>` : '';
  const vazio = !ss.length ? `<div class="empty"><b>Nada neste período</b>Nenhuma sessão de /prd ou de execução entre ${diaCurto(de)} e ${diaCurto(ate)}${S.proj !== 'todos' ? ' em ' + esc(S.proj) : ''}.</div>` : '';
  return `<div class="crumbs">Tokens · ${diaCurto(de)} a ${diaCurto(ate)}</div><h1 class="dtitle">Tokens e custo</h1>${filtros}${avisoCusto}${vazio}
    ${ss.length || lista.length ? `${kpis}${grafico}
    <div class="tkcols">
      <section><h3><span>PRDs</span><span>${S.tkSel.size ? 'só os marcados entram nos números' : 'toque para filtrar'}</span></h3><div class="plist">${linhasPrd}</div></section>
      <section><h3><span>Modelos</span><span><i class="lg lin"></i>entrada <i class="lg lca"></i>cache <i class="lg lout"></i>saída</span></h3><div class="mlist">${linhasMod}</div></section>
    </div>` : ''}
    <p class="ro">Só sessões do jig: as do /prd (pelo ID da sessão do Claude Code em que o PRD foi escrito) e as que o jig abriu para executar. Custo estimado pelo preço de API (tabela do tokscale); com assinatura, não é o que você paga. Tokens não somam modelos diferentes; dólares, sim.</p>`;
}

/* ---------- paleta ⌘K ---------- */
let palSel = 0;
function comandos() {
  const c = [], d = S.data; if (!d) return c;
  c.push(d.turno.estado !== 'parado' ? {r: 'Parar turno', d: 'depois da sessão atual', f: parar} : {r: 'Rodar turno', d: `${filaOrdenada().length} na fila`, f: rodar});
  for (const i of d.inbox.filter(x => x.tipo === 'pend')) c.push({r: `Responder ${i.prd.replace('/', ' · ')}`, d: prd(i.prd)?.pendencia?.rotulo || '', f: () => ir('inbox', i.id)});
  for (const i of d.inbox.filter(x => x.tipo === 'regra')) c.push({r: `Revisar regra ${i.regra}`, d: `proposta · ${i.proj}`, f: () => ir('inbox', i.id)});
  for (const p of d.prds.filter(p => p.status === 'rascunho' && !p.checagem.erros.length)) c.push({r: `Pôr ${p.proj} · ${p.id} na fila`, d: p.titulo, f: () => porNaFila(p)});
  for (const p of d.prds.filter(p => ['rodando', 'espera', 'fila'].includes(p.status) && p.harness.developer.pode_trocar)) c.push({r: `Trocar ${p.proj} · ${p.id} para ${HAR[p.harness.developer.outro].nome}`, d: 'developer, com handoff', f: () => trocarHarness(p)});
  c.push({r: 'Projeto: todos', d: '', f: () => trocarProj('todos')});
  for (const p of projetos()) c.push({r: `Projeto: ${p.nome}`, d: '', f: () => trocarProj(p.nome)});
  VIEWS.forEach(([k, rot], i) => c.push({r: `Ir para ${rot}`, d: String(i + 1), f: () => ir(k)}));
  for (const p of d.prds) c.push({r: `${p.proj} · ${p.id} ${p.titulo}`, d: ST[p.status]?.[1] || p.status, f: () => { S.proj = 'todos'; ir({rodando: 'rodando', espera: 'rodando', fila: 'fila', revisar: 'revisar', rascunho: 'rascunho'}[p.status] || 'fila', p.key); }});
  return c;
}
function abrirPal() { $('veil').hidden = false; $('palIn').value = ''; palSel = 0; desenharPal(); $('palIn').focus(); }
function fecharPal() { $('veil').hidden = true; }
function filtrados() { const q = $('palIn').value.toLowerCase().trim(); return comandos().filter(c => !q || (c.r + ' ' + c.d).toLowerCase().includes(q)); }
function desenharPal() { const l = filtrados(); palSel = Math.min(palSel, Math.max(l.length - 1, 0)); $('palList').innerHTML = l.map((c, i) => `<li class="${i === palSel ? 'sel' : ''}" data-i="${i}"><span>${esc(c.r)}</span><small>${esc(c.d)}</small></li>`).join('') || '<li><span>Nada encontrado</span></li>'; }
function executarPal(i) { const c = filtrados()[i]; fecharPal(); if (c) c.f(); }
function ir(view, sel) { S.view = view; S.sel = sel || null; S.selSpan = null; S.erro = ''; S.aberto = innerWidth <= 760 && (!!sel || view === 'tokens'); render('forcar'); ciclo(); }
function trocarProj(k) { S.proj = k; S.sel = null; S.selSpan = null; render('forcar'); ciclo(); }

/* ---------- tema ---------- */
const TEMAS = ['sistema', 'claro', 'escuro'];
function aplicarTema(t) {
  if (t === 'sistema') document.documentElement.removeAttribute('data-theme'); else document.documentElement.dataset.theme = t === 'claro' ? 'light' : 'dark';
  $('tema').textContent = 'tema: ' + t;
  try { localStorage.setItem('jig-tema', t); } catch (e) { /* sem armazenamento: vale só nesta aba */ }
}

/* ---------- eventos ---------- */
document.addEventListener('click', e => {
  const t = e.target;
  const nav = t.closest('[data-v]'); if (nav) return ir(nav.dataset.v);
  const mv = t.closest('[data-mover]'); if (mv) { e.stopPropagation(); return mover(mv.dataset.mover, +mv.dataset.dir); }
  const row = t.closest('.row'); if (row) { S.sel = row.dataset.k; S.selSpan = null; S.erro = ''; S.aberto = true; return render('forcar'); }
  const spn = t.closest('[data-span]'); if (spn) { S.selSpan = spn.dataset.span; return render('forcar'); }
  if (t.closest('[data-sofala]')) { S.soFala = !S.soFala; try { localStorage.setItem('jig.soFala', S.soFala ? '1' : ''); } catch (e) {} return render('forcar'); }
  const ac = t.closest('[data-acao]'); if (ac) { const a = ac.dataset.acao; if (a === 'rodar') rodar(); if (a === 'parar') parar(); if (a === 'voltar') { S.aberto = false; render(true); } return; }
  const tp = t.closest('[data-tkper]'); if (tp) { S.tkPer = tp.dataset.tkper; if (S.tkPer === 'custom' && !S.tkDe) { const [a, b] = periodo(); S.tkDe = a; S.tkAte = b; } return mudouFaixa(); }
  const tk = t.closest('[data-tkprd]'); if (tk) { const k = tk.dataset.tkprd; S.tkSel.has(k) ? S.tkSel.delete(k) : S.tkSel.add(k); return render('forcar'); }
  if (t.closest('[data-tklimpar]')) { S.tkSel.clear(); return render('forcar'); }
  const fi = t.closest('[data-fila]'); if (fi) return porNaFila(prd(fi.dataset.fila));
  const tr = t.closest('[data-trocar]'); if (tr) return trocarHarness(prd(tr.dataset.trocar));
  const vi = t.closest('[data-visto]'); if (vi) return marcarVisto(vi.dataset.visto);
  const ds = t.closest('[data-descartar]'); if (ds) { const r = regrasPropostas().find(x => x.key === ds.dataset.descartar) || (S.regras?.propostas || []).find(x => x.key === ds.dataset.descartar); return r && decidirRegra(r, false); }
  const li = t.closest('#palList li[data-i]'); if (li) return executarPal(+li.dataset.i);
  if (t === $('veil')) fecharPal();
});
$('proj').addEventListener('change', e => trocarProj(e.target.value));
$('abrirPal').addEventListener('click', abrirPal);
$('tema').addEventListener('click', () => { const atual = $('tema').textContent.replace('tema: ', ''); aplicarTema(TEMAS[(TEMAS.indexOf(atual) + 1) % TEMAS.length]); });
$('avisos').addEventListener('click', () => { if ('Notification' in window) Notification.requestPermission().then(() => render()); });
$('palIn').addEventListener('input', () => { palSel = 0; desenharPal(); });
document.addEventListener('toggle', e => {
  const d = e.target;
  if (d.dataset?.par) d.open ? S.parAberto.add(d.dataset.par) : S.parAberto.delete(d.dataset.par);
  if (d.dataset?.keep) d.open ? S.abertos.add(d.dataset.keep) : S.abertos.delete(d.dataset.keep);
}, true);
document.addEventListener('change', e => {
  const el = e.target;
  if (el.matches('[data-tkproj]')) return trocarProj(el.value);
  if (el.matches('[data-tkde]') && el.value) { S.tkDe = el.value; return mudouFaixa(); }
  if (el.matches('[data-tkate]') && el.value) { S.tkAte = el.value; return mudouFaixa(); }
  const f = e.target.closest('form'); if (!f) return;
  if (f.dataset.resp && e.target.name === 'op') {
    const p = prd(f.dataset.resp), novo = p?.pendencia?.acoes.find(a => a.id === e.target.value);
    S.rasc[f.dataset.resp] = {...(S.rasc[f.dataset.resp] || {}), op: e.target.value, texto: novo?.texto ? (S.rasc[f.dataset.resp]?.texto ?? novo.sugerido ?? '') : undefined};
    S.erro = ''; render('forcar'); document.querySelector('form[data-resp] textarea')?.focus();
  }
  if (f.dataset.regra) { const d = S.rasc['regra-' + f.dataset.regra]; d.escopo = f.querySelector('input[name=escopo]:checked').value; d.papeis = [...f.querySelectorAll('input[name=papel]:checked')].map(x => x.value); render('forcar'); }
});
document.addEventListener('input', e => {
  const f = e.target.closest('form'); if (!f) return;
  if (f.dataset.resp && e.target.name === 'texto') { S.rasc[f.dataset.resp] = {...(S.rasc[f.dataset.resp] || {}), texto: e.target.value}; if (S.erro) { S.erro = ''; f.querySelector('.err')?.remove(); } }
  if (f.dataset.regra && e.target.name === 'regra') S.rasc['regra-' + f.dataset.regra].texto = e.target.value;
});
function enviar(f) {
  if (f.dataset.regra) {
    const r = (S.regras?.propostas || []).find(x => x.key === f.dataset.regra), d = S.rasc['regra-' + f.dataset.regra];
    if (!r || !d) return;
    if (!d.texto.trim()) { S.erro = 'A regra não pode ficar vazia.'; return render('forcar'); }
    if (!d.papeis.length) { S.erro = 'Marque pelo menos um papel.'; return render('forcar'); }
    S.erro = ''; return decidirRegra(r, true, {texto: d.texto.trim(), papeis: d.papeis, escopo: d.escopo});
  }
  const p = prd(f.dataset.resp); if (!p?.pendencia) return;
  const opcoes = p.pendencia.acoes.filter(a => !a.comando), r = S.rasc[p.key] || {};
  const op = opcoes.find(o => o.id === (r.op || p.pendencia.sugestao)) || opcoes[0];
  const texto = ((r.texto !== undefined ? r.texto : op.sugerido) || '').trim();
  if (op.texto && !texto) { S.erro = 'Escreva a orientação: é ela que vai para os agentes.'; render('forcar'); document.querySelector('form[data-resp] textarea')?.focus(); return; }
  S.erro = ''; responder(p, op, op.texto ? texto : '');
}
document.addEventListener('submit', e => { e.preventDefault(); const f = e.target.closest('form[data-resp],form[data-regra]'); if (f) enviar(f); });
document.addEventListener('keydown', e => {
  const mod = e.metaKey || e.ctrlKey;
  if (mod && e.key.toLowerCase() === 'k') { e.preventDefault(); return $('veil').hidden ? abrirPal() : fecharPal(); }
  if (!$('veil').hidden) {
    if (e.key === 'Escape') return fecharPal();
    if (e.key === 'ArrowDown') { palSel++; desenharPal(); e.preventDefault(); }
    if (e.key === 'ArrowUp') { palSel = Math.max(0, palSel - 1); desenharPal(); e.preventDefault(); }
    if (e.key === 'Enter') { e.preventDefault(); executarPal(palSel); }
    return;
  }
  const emCampo = /TEXTAREA|INPUT|SELECT/.test(document.activeElement?.tagName) && document.activeElement.type !== 'radio' && document.activeElement.type !== 'checkbox';
  if (mod && e.key === 'Enter') { const f = document.querySelector('form[data-resp],form[data-regra]'); if (f) { e.preventDefault(); enviar(f); } return; }
  if (emCampo) { if (e.key === 'Escape') document.activeElement.blur(); return; }
  if (mod || e.altKey) return;
  const naForm = document.activeElement?.closest?.('form[data-resp]');
  if (/^[1-3]$/.test(e.key) && naForm) { const r = document.querySelectorAll('form[data-resp] input[name=op]')[+e.key - 1]; if (r) { r.checked = true; r.dispatchEvent(new Event('change', {bubbles: true})); } return; }
  if (/^[1-9]$/.test(e.key)) return ir(VIEWS[+e.key - 1][0]);
  if (e.key === 'j' || e.key === 'k') {
    const itens = itensDaVista(); if (!itens.length) return;
    let i = itens.findIndex(x => x.key === S.sel); i = e.key === 'j' ? Math.min(itens.length - 1, i + 1) : Math.max(0, i - 1);
    S.sel = itens[i].key; S.selSpan = null; S.erro = ''; render('forcar'); document.querySelector('.row.sel')?.scrollIntoView({block: 'nearest'});
  }
  if (e.key === 'r') { const ta = document.querySelector('form textarea'); if (ta) { e.preventDefault(); ta.focus(); } }
  if (e.key === 'Escape' && S.aberto) { S.aberto = false; render(true); }
});

let tema = 'sistema';
try { tema = localStorage.getItem('jig-tema') || 'sistema'; } catch (e) { /* sem armazenamento */ }
aplicarTema(TEMAS.includes(tema) ? tema : 'sistema');
render();
ciclo();
setInterval(ciclo, 2000);
setInterval(() => { if (S.data && S.data.turno.estado !== 'parado') render(); }, 1000);  // barras ao vivo entre as leituras
}
