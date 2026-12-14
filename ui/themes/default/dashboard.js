/* Bot the Builders · control screen. Plain JS, no build step, no external libraries.
 *
 * Three views: Live (one screen, no page scroll), Insights (charts) and Trail (report, commits, history).
 * Clicking a task, event or commit opens a drawer with the details.
 */
'use strict';

const $ = (id) => document.getElementById(id);
const COLORS = ['#4F46E5', '#0EA5E9', '#E11D48', '#7C3AED', '#64748B', '#c266ff', '#22c55e', '#f5a524'];
const ROLE_LABEL = { coder: 'Coder (builder, test writer)', planner: 'Planner (analyst, planner)', reviewer: 'Reviewer',
  requirements: 'Requirements analyst', architect: 'Architect', test_writer: 'Test writer', builder: 'Builder', fixer: 'Fixer' };
// Phases of our factory (config/factory.yaml). Setup = before tasks; Loop = per-task stations; Finish = after tasks.
const SETUP = ['intake', 'requirements', 'architecture', 'scaffold', 'plan'];
const LOOP = ['write-tests', 'build', 'test', 'review', 'commit'];
const FINISH = ['integration', 'deliver', 'done'];
const SHORT = { 'write-tests': 'Tests', 'final-check': 'Final check', requirements: 'Reqs', architecture: 'Design', scaffold: 'Base', integration: 'Verify' };
const VIEWS = ['live', 'insights', 'trail'];

let CFG = { phases: [], budgets: {}, chains: {} };
let S = null;            // /api/state
let M = null;            // /api/metrics
let NOW = null;          // /api/task/{current} while a task is being worked on
// A run that ended normally: all its work done, or stopped at its deadline (status "timeout").
const isFinished = (s) => !!s && (s.status === 'done' || s.status === 'timeout');
let APP = null;          // /api/app for a finished run: is its built app running
let appBusy = '';        // 'starting' | 'stopping' while a Run app / Stop app request is out
let EVENTS = [];
let nextIdx = 0;
let curRun = null;
let selRun = null;       // null = follow the latest run
let view = 'live';
let filter = 'important';
let breakdown = 'by_station';
let prevTasks = null;
let prevQ = null;
let prevStatus = null;
let metricsAt = -1;
let nowAt = '';
let busy = false;

// ---------------------------------------------------------------- helpers
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
function fmtK(n) {
  n = Number(n) || 0;
  if (n >= 1e6) return (n / 1e6).toFixed(n >= 1e7 ? 0 : 1) + 'M';
  if (n >= 1e3) return (n / 1e3).toFixed(n >= 1e4 ? 0 : 1) + 'k';
  return String(Math.round(n));
}
function fmtDur(sec) {
  sec = Math.max(0, Math.round(Number(sec) || 0));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(s).padStart(2, '0');
}
const fmtT = (sec) => fmtDur(sec);
const runQ = () => (curRun ? 'run=' + encodeURIComponent(curRun) : '');
const tsSec = (ts) => (ts ? new Date(ts).getTime() / 1000 : 0);   // event timestamps are local time
async function getJSON(url) {
  const r = await fetch(url, { cache: 'no-store' });
  if (!r.ok) throw new Error(url + ' ' + r.status);
  return r.json();
}
async function post(url, body) {
  const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  return r.json();
}
function toast(text, kind = '') {
  const t = document.createElement('div');
  t.className = 'toast ' + kind;
  t.innerHTML = text;
  $('toasts').appendChild(t);
  setTimeout(() => t.remove(), 6500);
}
const phaseLabel = (k) => (CFG.phases.find((p) => p.key === k) || {}).label || k;
const shortModel = (m) => String(m || '').replace(/^(groq|openrouter|ollama)\//, '').replace(/:free$/, '');
const maxAttempts = () => Number(CFG.budgets.max_attempts_per_task) || 3;
function lastStation() {
  for (let i = EVENTS.length - 1; i >= 0; i--) if (EVENTS[i].type === 'station') return EVENTS[i];
  return null;
}
function lastModelFor(taskId) {
  for (let i = EVENTS.length - 1; i >= 0; i--) {
    const e = EVENTS[i];
    if (e.type === 'llm_call' && e.task === taskId && e.role === 'coder') return e.model;
  }
  return null;
}
function counts(s) {
  const c = { done: 0, partial: 0, stuck: 0, working: 0, waiting: 0 };
  s.tasks.forEach((t) => { c[t.status] = (c[t.status] || 0) + 1; });
  return c;
}

// ---------------------------------------------------------------- polling
async function poll() {
  if (busy) return;
  busy = true;
  try {
    const s = await getJSON('/api/state' + (selRun ? '?run=' + encodeURIComponent(selRun) : ''));
    if (!s.run) { renderNoRun(); return; }
    if (s.run !== curRun) {
      curRun = s.run; EVENTS = []; nextIdx = 0; prevTasks = null; prevQ = null; prevStatus = null;
      metricsAt = -1; NOW = null; nowAt = '';
      $('timeline').innerHTML = '';
    }
    const ev = await getJSON(`/api/events?${runQ()}&since=${nextIdx}`);
    if (ev.next < nextIdx) EVENTS = [];
    EVENTS = EVENTS.concat(ev.events);
    const changed = ev.events.length > 0;
    nextIdx = ev.next;
    if (metricsAt !== nextIdx) { M = await getJSON('/api/metrics?' + runQ()); metricsAt = nextIdx; }
    const key = `${s.current}|${nextIdx}`;
    if (s.current && key !== nowAt) {
      try { NOW = await getJSON(`/api/task/${s.current}?${runQ()}`); } catch (e) { NOW = null; }
      nowAt = key;
    } else if (!s.current) NOW = null;
    APP = isFinished(s) ? await getJSON('/api/app?' + runQ()).catch(() => null) : null;
    S = s;
    notify(s);
    render(changed);
  } catch (err) {
    $('runPill').textContent = 'screen offline';
    $('runPill').className = 'pill failed';
  } finally {
    busy = false;
  }
}

async function loadRuns() {
  try {
    const r = await getJSON('/api/runs');
    const pick = $('runPicker');
    const keep = selRun || '';
    pick.innerHTML = '<option value="">Latest run (follow)</option>' + r.runs.map((x) =>
      `<option value="${esc(x.run)}">${esc(x.run)} · ${esc(x.status || '')}</option>`).join('');
    pick.value = keep;
    renderHistory(r.runs);
  } catch (e) { /* ignore */ }
}

// ---------------------------------------------------------------- notifications
function notify(s) {
  if (prevTasks) {
    for (const t of s.tasks) {
      if (prevTasks[t.id] === t.status) continue;
      if (t.status === 'done') toast(`<b>Task ${t.id} committed</b><br>${esc(t.title)}`, 'ok');
      if (t.status === 'partial') toast(`<b>Task ${t.id} partly done</b><br>${esc(t.partial || '')}`, 'warn');
      if (t.status === 'stuck') toast(`<b>Task ${t.id} stuck</b><br>${esc(t.stuck || '')}`, 'bad');
    }
  }
  prevTasks = Object.fromEntries(s.tasks.map((t) => [t.id, t.status]));
  if (prevQ !== null && (s.questions || '').length > prevQ.length) toast('<b>The factory asked a question</b><br>Answer it in the banner at the top.', 'bad');
  prevQ = s.questions || '';
  if (prevStatus === 'running' && isFinished(s)) toast(`<b>Run finished</b>${s.status === 'timeout' ? ' (deadline reached)' : ''}`, 'ok');
  prevStatus = s.status;
}

// ---------------------------------------------------------------- render
function render(eventsChanged) {
  renderHeader();
  if (view === 'live') {
    renderPipeline();
    renderBanner();
    renderTasks();
    renderNow();
    if (eventsChanged || !$('timeline').childElementCount) renderTimeline();
    renderVitals();
    renderModelsMini();
  } else if (view === 'insights') {
    renderCharts();
    renderModels();
  } else {
    renderTrail();
  }
}

function renderNoRun() {
  $('runPill').textContent = 'no run yet';
  $('runPill').className = 'pill';
  $('tasks').innerHTML = '<div class="empty">No run yet. Press <b>Start run</b> and paste a problem statement (add a repo folder only to change an existing codebase).</div>';
  $('now').innerHTML = '<div class="now-kicker">Ready</div><div class="now-title">Waiting for a run</div>';
}

function renderHeader() {
  const s = S;
  const pill = $('runPill');
  let label = s.status, cls = s.status;
  if (s.status === 'running' && !s.running) { label = 'interrupted'; cls = 'attention'; }
  if (s.running) { label = 'running'; cls = 'running'; }
  if (isFinished(s) && s.tasks.some((t) => t.status !== 'done' && t.status !== 'dropped')) cls = 'attention';
  pill.textContent = label;
  pill.className = 'pill ' + cls;
  // Restart only when the latest run needs it: stopped, crashed, or its process is gone (interrupted).
  const resumable = s.status === 'stopped' || s.status === 'failed' || (s.status === 'running' && !s.running);
  $('btnRestart').classList.toggle('hidden', !(s.latest && resumable));
  // Start run <-> Stop run: while the latest run is going, the same button stops it (an intervention).
  const live = !!(s.latest && s.running);
  const bs = $('btnStart');
  if ((bs.dataset.mode === 'stop') !== live) {
    bs.dataset.mode = live ? 'stop' : 'start';
    bs.textContent = live ? 'Stop run' : 'Start run';
    bs.classList.toggle('btn-cta', !live);
    bs.classList.toggle('btn-danger', live);
    bs.title = live ? 'Stop the running factory (counts as a human intervention). Restart resumes it from the last safe commit.'
      : 'Start a new run';
  }
  $('oldRunBanner').classList.toggle('hidden', !(selRun && !s.latest));
  const attention = s.tasks.some((t) => t.status === 'stuck') || (s.questions || '').trim();
  document.title = (s.running ? '● ' : '') + (attention ? '⚠ ' : '') + (CFG.team_display || 'Bot the Builders') + ' · Software Factory';
}

// ---------------------------------------------------------------- live: pipeline
function renderPipeline() {
  const s = S;
  const finished = isFinished(s);
  const live = s.running;
  const phase = s.phase;
  const cur = s.tasks.find((t) => t.id === s.current);
  const st = lastStation();
  const inStep = st && live ? fmtDur(Date.now() / 1000 - tsSec(st.ts)) : '';
  const state = (k, group) => {
    if (finished) return 'complete';
    const order = group;
    const pi = order.indexOf(phase);
    if (pi >= 0) {
      const ki = order.indexOf(k);
      return ki < pi ? 'complete' : ki === pi ? 'active' : '';
    }
    // phase is in another group
    const groups = [SETUP, LOOP, FINISH];
    const gi = groups.indexOf(group);
    const pgi = groups.findIndex((g) => g.includes(phase));
    if (group === LOOP && pgi === 2) return 'complete';
    return pgi > gi ? 'complete' : '';
  };
  // Progress bar under each card. Per-task steps: share of tasks that are past this step
  // (finished tasks, plus the current task for steps it already left). Setup/Finish: full when done,
  // a moving bar while running.
  const n = s.tasks.length;
  const through = s.tasks.filter((t) => ['done', 'unverified', 'stuck', 'dropped'].includes(t.status)).length;
  const progress = (k, group, cls) => {
    if (cls === 'complete' && (group !== LOOP || finished || !n)) return { p: 100, tip: 'done' };
    if (group === LOOP && n) {
      const pi = LOOP.indexOf(phase);
      const passed = Math.min(n, through + (cur && pi >= 0 && LOOP.indexOf(k) < pi ? 1 : 0));
      return { p: Math.round((passed / n) * 100), tip: `${passed} of ${n} tasks past this step`, indet: cls === 'active' && live && !passed };
    }
    return { p: 0, tip: '', indet: cls === 'active' && live };
  };
  const stepHTML = (k, group) => {
    const cls = state(k, group);
    const pr = progress(k, group, cls);
    let sub = '';
    if (cls === 'active') {
      sub = inStep ? inStep + ' in step' : '';
      if (group === LOOP && cur && k !== 'write-tests') sub = `try ${cur.attempts || 1}` + (inStep ? ' · ' + inStep : '');
    }
    return `<div class="step ${cls}${cls === 'active' && live ? ' is-live' : ''}${pr.indet ? ' indet' : ''}" style="--p:${pr.p}%"
      title="${esc(phaseLabel(k) + (pr.tip ? ' · ' + pr.tip : ''))}" role="progressbar" aria-label="${esc(phaseLabel(k))}"
      aria-valuemin="0" aria-valuemax="100"${pr.indet ? '' : ` aria-valuenow="${pr.p}"`}>
      <div class="label">${esc(SHORT[k] || phaseLabel(k))}</div><div class="sub">${esc(sub)}</div></div>`;
  };
  const taskdots = s.tasks.map((t) => `<i class="${t.status}" title="task ${t.id}: ${esc(t.status)}"></i>`).join('');
  const loopHead = n
    ? `per task · ${cur ? `task ${cur.id} of ${n}` : finished ? `${n} of ${n} tasks` : `${n} tasks planned`}<span class="taskdots">${taskdots}</span>`
    : 'per task · planned after analysis';
  $('pipeline').innerHTML = `
    <div class="pgroup setup"><div class="pgroup-h"><span>Setup</span></div><div class="steps">${SETUP.map((k) => stepHTML(k, SETUP)).join('')}</div></div>
    <div class="pgroup loop"><div class="pgroup-h"><span>⟳ ${loopHead}</span>${cur ? `<span>try ${cur.attempts || 0} of ${maxAttempts()}</span>` : ''}</div>
      <div class="steps">${LOOP.map((k) => stepHTML(k, LOOP)).join('')}</div></div>
    <div class="pgroup finish"><div class="pgroup-h"><span>Finish</span></div><div class="steps">${FINISH.map((k) => stepHTML(k, FINISH)).join('')}</div></div>`;
}

// ---------------------------------------------------------------- live: attention banner
function lastQuestion(text) {
  const blocks = String(text || '').split(/\n(?=## )/).map((b) => b.trim()).filter(Boolean);
  if (!blocks.length) return null;
  const lines = blocks[blocks.length - 1].split('\n').map((l) => l.trim()).filter(Boolean);
  const title = (lines[0] || '').replace(/^##\s*/, '');
  const body = lines.slice(1).join(' ').split(/(?<=\.)\s/)[0] || '';
  return { title, body };
}
function renderBanner() {
  const s = S;
  const q = (s.questions || '').trim();
  const key = `${s.run}|${q.length}`;
  const show = q && s.latest && localStorage.getItem('dismissedQ') !== key;
  const b = $('banner');
  b.classList.toggle('hidden', !show);
  if (!show) return;
  const lq = lastQuestion(q) || { title: 'The factory has a question', body: '' };
  b.classList.toggle('bad', s.tasks.some((t) => t.status === 'stuck'));
  $('bannerTitle').textContent = 'Factory question · ' + lq.title;
  $('bannerBody').textContent = lq.body + '  (click to read it in full)';
  b.dataset.key = key;
}

// ---------------------------------------------------------------- live: tasks
function dotsFor(t) {
  const out = [];
  for (let i = 1; i <= maxAttempts(); i++) {
    const g = t.gates.filter((x) => x.attempt === i).pop();
    let cls = 'dot';
    if (g) cls += g.ok ? ' ok' : ' bad';
    else if (t.status === 'working' && i === t.attempts) cls += ' run';
    else if (i <= t.attempts) cls += ' bad';
    out.push(`<i class="${cls}" title="attempt ${i}${g ? (g.ok ? ': gate passed' : ': gate failed') : ''}"></i>`);
  }
  return `<span class="dots">${out.join('')}</span>`;
}
function renderTasks() {
  const s = S;
  const n = s.tasks.length;
  if (!n) {
    $('tasks').innerHTML = `<div class="empty">${s.running ? 'Analysing the repo and planning tasks…' : 'No tasks were planned in this run.'}</div>`;
    $('taskSummary').textContent = '';
    return;
  }
  const c = counts(s);
  $('taskSummary').textContent = `${c.done + c.partial + c.stuck} of ${n} finished · click for details`;
  $('tasks').innerHTML = s.tasks.map((t) => {
    const note = t.status === 'partial' ? t.partial : t.status === 'stuck' ? t.stuck : '';
    return `<div class="task ${t.status}" data-task="${t.id}">
      <div class="tid">${t.id}</div>
      <div>
        <div class="ttl">${esc(t.title)}</div>
        <div class="meta">${dotsFor(t)}<span>${fmtK(t.tokens)} tok</span>
          ${t.sha ? `<code>${esc(t.sha.slice(0, 7))}</code>` : ''}
          ${t.station ? `<span>now: <b>${esc(phaseLabel(t.station))}</b></span>` : ''}
          ${note ? `<span style="color:var(--${t.status === 'stuck' ? 'bad' : 'warn'})">${esc(note)}</span>` : ''}</div>
      </div>
      <span class="status ${t.status}">${t.status}</span></div>`;
  }).join('');
}

// ---------------------------------------------------------------- live: now card
// Why a gate failed, in a few words: failing tests, regressions, lint, build, or a suite that could not run.
function gateWhy(g) {
  if (!g || g.ok) return '';
  const why = [];
  if (g.suite_ran === false) why.push('tests could not run');
  if (g.failing) why.push(`${g.failing} failing`);
  if (g.regressions) why.push(`${g.regressions} regressed`);
  if (g.lint_ok === false) why.push('lint');
  if (g.build_ok === false) why.push('build');
  return why.join(', ') || 'checks failed';
}
function attemptFlow(a, current) {
  const g = a.gate;
  const parts = [`<span class="tag info">${esc(shortModel(a.model) || 'build')}</span>`];
  if (a.edit_errors) parts.push('<span class="tag bad">edits rejected</span>');
  if (g) parts.push(`<span class="tag ${g.ok ? 'ok' : 'bad'}" title="${g.passed}/${g.total} tests pass">gate ${g.ok ? `✓ ${g.passed}/${g.total}` : '✕ ' + esc(gateWhy(g))}</span>`);
  if (a.review) parts.push(`<span class="tag ${a.review.approve ? 'ok' : 'warn'}">review ${a.review.approve ? '✓' : '✕'}</span>`);
  if (a.retry) parts.push('<span class="tag warn">reverted</span>');
  if (current && !g && !a.retry && !a.edit_errors) parts.push('<span class="tag">in progress…</span>');
  return parts.join('<span class="arrow">→</span>');
}
function renderNow() {
  const s = S, c = counts(s), n = s.tasks.length;
  const st = lastStation();
  const inStep = st ? fmtDur(Date.now() / 1000 - tsSec(st.ts)) : '';
  let html;
  if (isFinished(s) || s.status === 'failed' || (s.status === 'running' && !s.running) || s.status === 'stopped') {
    const lt = s.last_tests || {};
    const kicker = s.status === 'done' ? 'Run finished' : s.status === 'timeout' ? 'Run finished · deadline reached'
      : s.status === 'failed' ? 'Factory crashed' : 'Interrupted';
    const title = isFinished(s)
      ? `${c.done + c.partial} of ${n} tasks delivered${c.partial || c.stuck ? ` · ${c.partial} partial · ${c.stuck} stuck` : ''}`
      : s.status === 'failed' ? 'See the Trail view and logs.jsonl for the error' : 'The factory process is not running. Press Restart to resume from the last safe commit.';
    html = `<div class="now-kicker">${kicker}</div>
      <div class="now-head"><div class="now-title">${esc(title)}</div>${isFinished(s) ? appActions() : ''}</div>
      <div class="now-summary">
        <div><b>${lt.passed ?? 0}/${lt.total ?? 0}</b><span>tests passing</span></div>
        <div><b>${s.commits || 0}</b><span>commits</span></div>
        <div><b>${fmtK((s.usage || {}).total_tokens)}</b><span>tokens</span></div>
        <div><b>${fmtDur(s.active_seconds)}</b><span>active time</span></div></div>`;
  } else {
    const cur = s.tasks.find((t) => t.id === s.current);
    if (!cur) {
      const what = { intake: 'Reading the problem statement', requirements: 'Writing requirements and acceptance criteria',
        architecture: 'Choosing the stack and designing the app', scaffold: 'Creating the app from a template',
        plan: 'Splitting the work into tasks', integration: 'Running the app in Docker and testing it end to end',
        deliver: 'Writing the summary and delivering' }[s.phase] || phaseLabel(s.phase);
      html = `<div class="now-top"><div class="now-kicker">Now · setup</div><span class="muted">${inStep} in step</span></div>
        <div class="now-title">${esc(what)}</div>`;
    } else {
      const model = lastModelFor(cur.id);
      const tries = (NOW && NOW.task && NOW.task.id === cur.id ? NOW.attempts : []).map((a) =>
        `<div class="try"><span class="n">try ${a.attempt}</span><span class="flow">${attemptFlow(a, a.attempt === cur.attempts)}</span></div>`).join('');
      html = `<div class="now-top"><div class="now-kicker">Now · task ${cur.id} of ${n}</div><span class="muted">${inStep} in step</span></div>
        <div class="now-title" data-task="${cur.id}" style="cursor:pointer">${esc(cur.title)}</div>
        <div class="now-meta"><span class="tag info">${esc(phaseLabel(s.phase))}</span>
          <span>try <b>${cur.attempts || 1}</b> of ${maxAttempts()}</span>
          ${model ? `<span>model <b>${esc(shortModel(model))}</b></span>` : ''}
          <span><b>${fmtK(cur.tokens)}</b> tokens so far</span></div>
        ${tries ? `<div class="tries">${tries}</div>` : ''}`;
    }
  }
  $('now').innerHTML = html;
}

// ---------------------------------------------------------------- finished run: Run app / Stop app / Download PDF
// None of these change the run, so none is a human intervention.
const runningParts = () => ((APP && APP.parts) || []).filter((p) => p.running);
// A backend's page: its own API docs when its stack has one (FastAPI /docs), else the factory's API explorer
// (routes read from its code, with a Try button), served by the control server at /explorer.
const apiPage = (p) => p.docs_url || `/explorer?${runQ()}&part=${encodeURIComponent(p.part)}`;
// The page to open: the frontend if there is one; for a backend-only (API) app its API page.
function appUrl(parts) {
  const fe = parts.find((p) => p.part === 'frontend');
  if (fe) return fe.url;
  const p = parts[0];
  return p ? apiPage(p) : '';
}
function appActions() {
  const up = runningParts();
  const pdf = `<a class="btn btn-ghost" href="/report?${runQ()}&print=1" target="_blank" rel="noopener"
    title="Open the run report as a printable page; choose &quot;Save as PDF&quot;. Not an intervention.">Download PDF</a>`;
  let app;
  if (appBusy) {
    app = `<button class="btn btn-primary" disabled>${appBusy === 'starting' ? 'Starting…' : 'Stopping…'}</button>`;
  } else if (up.length) {
    // every running part gets a link: the app (frontend) and, separately, the API with its health/docs page
    const api = up.filter((p) => p.part !== 'frontend' && up.length > 1)
      .map((p) => `<a class="btn btn-ghost" href="${esc(apiPage(p))}" target="_blank" rel="noopener"
        title="The ${esc(p.part)} (API) is running at ${esc(p.url)}: open its routes and try them">${esc(p.part)} API ✓</a>`).join('');
    app = `<a class="btn btn-primary" href="${esc(appUrl(up))}" target="_blank" rel="noopener"
      title="Open the running app (${esc(appUrl(up))}). Not an intervention.">Open app</a>${api}
      <button class="btn btn-danger" data-app="stop" title="Stop the app on this machine. Not an intervention.">Stop app</button>`;
  } else {
    app = `<button class="btn btn-primary" data-app="start" title="Start the built app on this machine and open it. Not an intervention.">Run app</button>`;
  }
  return `<div class="now-actions">${app}${pdf}</div>`;
}
async function runApp() {
  const run = curRun;
  // Open the tab inside the click, or the browser blocks it as a popup once the (slow) start returns.
  const tab = window.open('', '_blank');
  if (tab) { tab.opener = null; tab.document.title = 'Starting the app…'; tab.document.body.textContent = 'Starting the app… this tab opens it when it is ready.'; }
  appBusy = 'starting'; renderNow();
  try {
    const r = await post('/api/app/start?run=' + encodeURIComponent(run));
    const ok = (r.parts || []).filter((p) => p.ok);
    const dbLine = r.database ? `<br>database: ${r.database.ok ? 'running (docker compose)' : esc(r.database.note || 'did not start')}` : '';
    if (r.ok && appUrl(ok)) {
      if (tab) tab.location.href = appUrl(ok); else window.open(appUrl(ok), '_blank', 'noopener');
      toast(`<b>App running</b><br>${(r.parts || []).map((p) => `${esc(p.part)}: ${p.ok ? esc(p.url) : 'did not start'}`).join('<br>')}${dbLine}`, 'ok');
    } else {
      if (tab) tab.close();
      const why = r.error ? esc(r.error)
        : (r.parts || []).map((p) => esc(`${p.part}: ${p.reason || 'did not start'}`)).join('<br>') || 'There is no app to start.';
      toast(`<b>The app did not start</b><br>${why}${dbLine}`, 'bad');
    }
  } catch (e) {
    if (tab) tab.close();
    toast('<b>The app did not start</b><br>The control server did not answer.', 'bad');
  } finally {
    appBusy = '';
    if (run === curRun) APP = await getJSON('/api/app?' + runQ()).catch(() => APP);
    if (S) renderNow();
  }
}
async function stopApp() {
  const run = curRun;
  appBusy = 'stopping'; renderNow();
  try {
    const r = await post('/api/app/stop?run=' + encodeURIComponent(run));
    toast(`<b>App stopped</b>${(r.notes || []).map((n) => '<br>' + esc(n)).join('')}`, 'ok');
  } catch (e) {
    toast('<b>Could not stop the app</b><br>The control server did not answer.', 'bad');
  } finally {
    appBusy = '';
    if (run === curRun) APP = await getJSON('/api/app?' + runQ()).catch(() => APP);
    if (S) renderNow();
  }
}
$('now').addEventListener('click', (ev) => {
  const b = ev.target.closest('[data-app]');
  if (!b || appBusy) return;
  if (b.dataset.app === 'start') runApp(); else stopApp();
});

// ---------------------------------------------------------------- live: activity feed
const CHECK = new Set(['gate', 'review', 'retry']);
function isProblem(e) {
  return ['llm_error', 'edit_errors', 'stuck', 'fatal', 'retry', 'task_partial', 'budget', 'json_retry'].includes(e.type)
    || e.type.endsWith('_failed') || (e.type === 'gate' && !e.ok) || (e.type === 'review' && !e.approve);
}
function fmtEvent(e) {
  const tk = e.task ? ` <span class="d">· task ${e.task}</span>` : '';
  const first = (x) => esc(String(x || '').split('\n').find((l) => l.trim()) || '').slice(0, 140);
  switch (e.type) {
    case 'station': return { c: 'station', i: '▶', h: `<b>${esc(phaseLabel(e.station))}</b>${e.attempt ? ` <span class="d">try ${e.attempt}</span>` : ''}${tk}` };
    case 'llm_call': return { c: 'model', i: '◆', h: `${esc(e.role || 'model')} → <b>${esc(shortModel(e.model))}</b> <span class="d">${fmtK((e.prompt_tokens || 0) + (e.completion_tokens || 0))} tok${e.seconds ? ' · ' + e.seconds + 's' : ''}</span>` };
    case 'llm_error': return { c: 'bad', i: '!', h: `<b>Model error</b> ${esc(shortModel(e.model))} <span class="d">${esc((e.error || '').slice(0, 90))}</span> <span class="d">→ trying next model</span>` };
    case 'json_retry': return { c: 'warn', i: '↺', h: '<b>Bad JSON</b> <span class="d">asked the model again</span>' };
    case 'gate': return e.ok
      ? { c: 'ok', i: '✓', h: `<b>Gate passed</b> <span class="d">${e.passed}/${e.total} tests, 0 regressions</span>${tk}` }
      : { c: 'bad', i: '✕', h: `<b>Gate failed</b> <span class="d">${esc(gateWhy(e))} · ${e.passed}/${e.total} tests pass</span>${tk}` };
    case 'retry': return { c: 'warn', i: '↺', h: `<b>Reverted, retrying</b> <span class="d">${first(e.why)}</span>` };
    case 'review': return e.approve
      ? { c: 'ok', i: '✓', h: `<b>Review approved</b>${tk}` }
      : { c: 'warn', i: '✎', h: `<b>Review rejected</b> <span class="d">${esc((e.problems || []).join('; ').slice(0, 120))}</span>` };
    case 'plan': return { c: 'station', i: '☰', h: `<b>Plan: ${(e.tasks || []).length} task(s)</b> <span class="d">${esc((e.tasks || []).join(' | ').slice(0, 160))}</span>` };
    case 'analysis': return { c: 'station', i: '⌕', h: `<b>Analysis</b> <span class="d">${esc((e.summary || '').slice(0, 150))}</span>` };
    case 'baseline': return { c: 'ok', i: '◎', h: `<b>Baseline</b> <span class="d">${e.passed}/${e.total} tests pass · lint ${e.lint_ok ? 'ok' : 'n/a'} · build ${e.build_ok ? 'ok' : 'n/a'}</span>` };
    case 'tests_written': return { c: 'model', i: 'T', h: `<b>Tests written</b> <span class="d">${esc((e.files || []).join(', '))} · ${e.failing_before_build} failing before build</span>` };
    case 'task_done': return { c: 'ok', i: '✔', h: `<b>Task ${e.task} committed</b> <span class="d">${e.sha ? esc(String(e.sha).slice(0, 7)) : 'no changes'}</span>` };
    case 'task_partial': return { c: 'warn', i: '½', h: `<b>Task ${e.task} kept as partial</b> <span class="d">${e.failing} test(s) still failing</span>` };
    case 'stuck': return { c: 'bad', i: '■', h: `<b>Task ${e.task} stuck</b> <span class="d">${esc(e.reason)}</span>` };
    case 'edit_errors': return { c: 'bad', i: '!', h: `<b>Edits rejected</b> <span class="d">${esc((e.errors || []).join('; ').slice(0, 120))}</span>` };
    case 'resume': return { c: 'warn', i: '⟳', h: `<b>Resumed</b> <span class="d">from ${esc(String(e.safe_sha || '').slice(0, 7))} (restart #${e.resumes})</span>` };
    case 'finished': return e.done != null
      ? { c: 'ok', i: '★', h: `<b>Finished</b> <span class="d">${e.done}/${e.total} tasks · ${e.tests_passed}/${e.tests_total} tests</span>` }
      : { c: e.status === 'done' ? 'ok' : 'bad', i: '★', h: `<b>Run ended</b> <span class="d">${esc(e.status || '')}</span>` };
    case 'notice': return { c: '', i: 'i', h: `<span class="d">${esc(String(e.what || '').slice(0, 140))}</span>${tk}` };
    case 'human': return { c: 'warn', i: '✋', h: `<b>Human: ${esc(e.action || '')}</b> <span class="d">counted as an intervention</span>` };
    case 'option': return { c: '', i: '⚙', h: `<b>Run option</b> <span class="d">${esc(e.key)} = ${esc(JSON.stringify(e.value))} · from ${esc(e.source)} (input)</span>` };
    case 'question': return { c: 'warn', i: '?', h: `<b>Question</b> <span class="d">${esc(String(e.question || '').slice(0, 140))}</span>` };
    case 'answer': return { c: 'warn', i: '✋', h: `<b>Answer from a person</b> <span class="d">${esc(String(e.answer || '').slice(0, 120))}</span>` };
    case 'heldback': return { c: e.ok ? 'ok' : 'warn', i: 'H', h: `<b>Held-back tests</b> <span class="d">${e.passed}/${e.total} pass · tests the builder never saw (forecast for hidden tests)</span>` };
    case 'health': return e.ok
      ? { c: 'ok', i: '◉', h: `<b>App check passed</b> <span class="d">the app started and answered · ${esc(e.image || '')}</span>` }
      : e.ok === false ? { c: 'bad', i: '◉', h: `<b>Runtime check failed</b> <span class="d">${esc(e.reason || '')}</span>` }
      : { c: 'warn', i: '◉', h: `<b>Runtime check skipped</b> <span class="d">${esc(e.reason || '')}</span>` };
    case 'fatal': return { c: 'bad', i: '✕', h: `<b>Factory stopped on an error</b> <span class="d">${esc(String(e.error || 'see details').slice(0, 140))}</span>` };
    case 'budget': return { c: 'bad', i: '⏱', h: `<b>Time budget reached</b> <span class="d">${esc(e.what)}</span>` };
    default: return { c: e.type.endsWith('_failed') ? 'bad' : '', i: '·', h: `<b>${esc(e.type)}</b>` };
  }
}
function feedRows() {
  if (filter === 'all') return EVENTS.map((e) => ({ e }));
  if (filter === 'check') return EVENTS.filter((e) => CHECK.has(e.type)).map((e) => ({ e }));
  if (filter === 'problem') return EVENTS.filter(isProblem).map((e) => ({ e }));
  // Important: model calls and model errors are folded into the step they belong to.
  const rows = [];
  for (const e of EVENTS) {
    const last = rows[rows.length - 1];
    if (e.type === 'llm_call' && last) { (last.calls = last.calls || []).push(e); continue; }
    if ((e.type === 'llm_error' || e.type === 'json_retry') && last) { last.errors = (last.errors || 0) + 1; continue; }
    rows.push({ e });
  }
  return rows;
}
function renderTimeline() {
  const rows = feedRows().slice(-400);
  const box = $('timeline');
  box.innerHTML = rows.length ? rows.map((r) => {
    const f = fmtEvent(r.e);
    let extra = '';
    if (r.calls) {
      const models = [...new Set(r.calls.map((c) => shortModel(c.model)))].join(', ');
      const tok = r.calls.reduce((a, c) => a + (c.prompt_tokens || 0) + (c.completion_tokens || 0), 0);
      extra += ` <span class="d">· ${esc(models)} · ${fmtK(tok)} tok</span>`;
    }
    if (r.errors) extra += ` <span style="color:var(--warn)">· ${r.errors} model error${r.errors > 1 ? 's' : ''}, fell back</span>`;
    return `<div class="ev ${f.c}" data-ev="${r.e.idx}"><span class="t">${esc((r.e.ts || '').slice(11))}</span><span class="i">${f.i}</span><span class="m">${f.h}${extra}</span></div>`;
  }).join('') : '<div class="empty">No events for this filter yet.</div>';
  $('eventCount').textContent = `${EVENTS.length} events`;
  if ($('autoscroll').checked) box.scrollTop = box.scrollHeight;
}

// ---------------------------------------------------------------- live: vital signs + models
function sparkline(points, w = 90, h = 28) {
  if (!points || points.length < 2) return '';
  const max = Math.max(...points) || 1;
  const step = w / (points.length - 1);
  const d = points.map((v, i) => `${i ? 'L' : 'M'}${(i * step).toFixed(1)},${(h - (v / max) * h).toFixed(1)}`).join('');
  return `<svg class="spark" width="${w}" height="${h}"><path d="${d}" fill="none" stroke="#0EA5E9" stroke-width="1.6"/></svg>`;
}
function vital(k, v, s, opt = {}) {
  const bar = opt.pct != null ? `<div class="bar"><i style="width:${Math.min(100, Math.max(0, opt.pct))}%"></i></div>` : '';
  return `<div class="vital" style="${opt.accent ? '--accent:' + opt.accent : ''}">${opt.spark || ''}
    <div class="k">${esc(k)}</div><div class="v">${v}</div><div class="s">${s}</div>${bar}</div>`;
}
function renderVitals() {
  const s = S, u = s.usage || {}, lt = s.last_tests || {}, b = s.baseline || {};
  const n = s.tasks.length, c = counts(s);
  const tl = (M && M.timeline) || [];
  const gates = ((M && M.gates) || []).slice(-16);
  const gateDots = gates.length ? `<span class="dots" style="margin-left:6px">${gates.map((g) => `<i class="dot ${g.ok ? 'ok' : 'bad'}" title="task ${g.task ?? '-'} try ${g.attempt ?? '-'}: ${g.passed}/${g.total}"></i>`).join('')}</span>` : '';
  const added = (lt.total || 0) - (b.total || 0);
  // the run's own Time budget (start form); none given -> only the time, no "/ …m" and no bar
  const budgetMin = Number(s.budget_minutes) || 0;
  const testsOk = lt.total && lt.passed === lt.total;
  $('vitals').innerHTML = [
    vital('Tasks delivered', `${c.done + c.partial}<small> / ${n}</small>`,
      `${c.partial} partial · ${c.stuck} stuck · ${s.commits || 0} commits`,
      { pct: n ? ((c.done + c.partial) / n) * 100 : 0, accent: c.stuck ? 'var(--bad)' : c.partial ? 'var(--warn)' : 'var(--ok)' }),
    vital('Tests passing', `${lt.passed ?? 0}<small> / ${lt.total ?? 0}</small>`,
      `baseline ${b.passed ?? '-'}/${b.total ?? '-'}${added > 0 ? ` · +${added} new` : ''}<br>gate runs${gateDots || ' -'}`,
      { accent: testsOk ? 'var(--ok)' : lt.total ? 'var(--bad)' : '' }),
    vital('Tokens', fmtK(u.total_tokens),
      `${fmtK(u.prompt_tokens)} in · ${fmtK(u.completion_tokens)} out · ${u.calls || 0} calls<br>cost $${(u.cost_usd || 0).toFixed(2)} (≈ $${(u.equivalent_cost_usd || 0).toFixed(3)} if paid)`,
      { spark: sparkline(tl.map((p) => p.prompt + p.completion)) }),
    vital('Hands-off', `${s.interventions ?? 0}<small> interventions</small>`,
      appLine(s)
      + `${s.overrides ?? 0} start option(s), part of the input<br>loops: ${(s.loops || {}).retries ?? 0} retries · ${(s.loops || {}).repeated_errors ?? 0} repeated · ${(s.loops || {}).stuck ?? 0} stuck`
      + ((s.held_back || {}).total ? `<br>held-back tests ${s.held_back.passed}/${s.held_back.total}` : ''),
      { accent: (s.interventions || 0) === 0 ? 'var(--ok)' : 'var(--warn)' }),
    vital('Active time', `${fmtDur(s.active_seconds)}${budgetMin ? `<small> / ${budgetMin}m</small>` : ''}`,
      s.resumes ? `restarted ${s.resumes}×` : 'sleep and stops are not counted',
      { pct: budgetMin ? (s.active_seconds / 60 / budgetMin) * 100 : null }),
  ].join('');
  $('updated').textContent = 'updated ' + new Date().toLocaleTimeString();
}
// The app line of the Hands-off card: live state from /api/app, else the result of the run's end-of-run check.
function appLine(s) {
  const up = runningParts();
  if (up.length) return `app running: <a href="${esc(appUrl(up))}" target="_blank" rel="noopener">${esc(appUrl(up))}</a><br>`;
  if (!s.app) return '';
  if (s.app.ok) return `app check passed${isFinished(s) ? ' · not running' : ''}<br>`;
  return s.app.ok === false ? 'app check failed<br>' : '';
}
function modelRows() {
  const bm = (M && M.by_model) || {};
  const chains = CFG.chains || {};
  const names = new Set(Object.keys(bm));
  Object.values(chains).forEach((ch) => ch.forEach((m) => names.add(m)));
  return [...names].map((name) => {
    const m = bm[name] || { calls: 0, errors: 0, prompt: 0, completion: 0, avg_seconds: null };
    const roles = Object.entries(chains).filter(([, ch]) => ch.includes(name)).map(([r, ch]) => `${r} #${ch.indexOf(name) + 1}`);
    const tok = (m.prompt || 0) + (m.completion || 0);
    const tries = m.calls + m.errors;
    const health = !tries ? '' : m.errors === 0 ? 'ok' : m.calls ? 'warn' : 'bad';
    const healthText = !tries ? 'unused' : m.errors === 0 ? 'healthy' : m.calls ? 'flaky' : 'failing';
    return { name, m, roles, tok, health, healthText };
  }).sort((a, b) => b.tok - a.tok || b.m.errors - a.m.errors);
}
function renderModelsMini() {
  $('modelsMini').innerHTML = modelRows().map((r) =>
    `<div class="mrow" title="${esc(r.name)} · ${esc(r.healthText)}${r.roles.length ? ' · ' + esc(r.roles.join(', ')) : ''}">
      <i class="hd ${r.health}"></i><span class="nm">${esc(shortModel(r.name))}</span>
      <span class="st">${r.m.calls} calls${r.m.errors ? ` · ${r.m.errors} err` : ''}${r.m.avg_seconds != null ? ` · ${r.m.avg_seconds}s` : ''}</span></div>`).join('')
    || '<div class="muted">No models configured.</div>';
}

// ---------------------------------------------------------------- insights: charts
let tipEl = null;
function tip(html, x, y) {
  if (!tipEl) { tipEl = document.createElement('div'); tipEl.className = 'tip'; document.body.appendChild(tipEl); }
  if (html == null) { tipEl.style.display = 'none'; return; }
  tipEl.innerHTML = html; tipEl.style.display = 'block';
  tipEl.style.left = Math.min(x + 14, window.innerWidth - 220) + 'px'; tipEl.style.top = (y + 12) + 'px';
}
function axes(w, h, pad, maxY, maxX, fmtX) {
  let g = '';
  for (let i = 0; i <= 4; i++) {
    const y = pad.t + ((h - pad.t - pad.b) * i) / 4;
    g += `<line class="grid" x1="${pad.l}" x2="${w - pad.r}" y1="${y}" y2="${y}"/><text x="${pad.l - 6}" y="${y + 3}" text-anchor="end">${fmtK(maxY * (1 - i / 4))}</text>`;
  }
  for (let i = 0; i <= 4; i++) {
    const x = pad.l + ((w - pad.l - pad.r) * i) / 4;
    g += `<text x="${x}" y="${h - 6}" text-anchor="middle">${fmtX((maxX * i) / 4)}</text>`;
  }
  return g;
}
function emptyChart(el, text) { el.innerHTML = `<div class="empty" style="height:100%;display:grid;place-items:center">${text}</div>`; }

function chartTimeline() {
  const el = $('chTimeline');
  const tl = (M && M.timeline) || [];
  if (!tl.length) return emptyChart(el, 'No model calls yet.');
  const w = el.clientWidth || 600, h = el.clientHeight || 220, pad = { l: 44, r: 12, t: 10, b: 24 };
  const pts = [{ t: 0, prompt: 0, completion: 0 }, ...tl];
  const maxX = Math.max(1, pts[pts.length - 1].t, ...((M.gates || []).map((g) => g.t)));
  const maxY = Math.max(1, ...pts.map((p) => p.prompt + p.completion)) * 1.08;
  const X = (t) => pad.l + (t / maxX) * (w - pad.l - pad.r);
  const Y = (v) => h - pad.b - (v / maxY) * (h - pad.t - pad.b);
  const step = (f) => pts.map((p, i) => (i ? `H${X(p.t).toFixed(1)}V${Y(f(p)).toFixed(1)}` : `M${X(0)},${Y(0)}`)).join('');
  const lineP = step((p) => p.prompt), lineT = step((p) => p.prompt + p.completion);
  const last = pts[pts.length - 1];
  const marks = (M.gates || []).map((g) => `<circle cx="${X(g.t)}" cy="${h - pad.b}" r="4.5" fill="${g.ok ? '#22c55e' : '#E11D48'}" stroke="#141120" stroke-width="1.5"><title>gate ${g.ok ? 'passed' : 'failed'} · task ${g.task ?? '-'} try ${g.attempt ?? '-'}</title></circle>`).join('');
  el.innerHTML = `<svg viewBox="0 0 ${w} ${h}">
    <defs><linearGradient id="gT" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#0EA5E9" stop-opacity=".45"/><stop offset="1" stop-color="#0EA5E9" stop-opacity=".03"/></linearGradient>
    <linearGradient id="gP" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#4F46E5" stop-opacity=".75"/><stop offset="1" stop-color="#4F46E5" stop-opacity=".1"/></linearGradient></defs>
    ${axes(w, h, pad, maxY, maxX, fmtT)}
    <path d="${lineT}H${X(last.t)}V${Y(0)}Z" fill="url(#gT)"/><path d="${lineT}" fill="none" stroke="#0EA5E9" stroke-width="2"/>
    <path d="${lineP}H${X(last.t)}V${Y(0)}Z" fill="url(#gP)"/><path d="${lineP}" fill="none" stroke="#c266ff" stroke-width="2"/>
    ${marks}<line id="hov" x1="0" x2="0" y1="${pad.t}" y2="${h - pad.b}" stroke="#fff" stroke-opacity=".25" style="display:none"/>
    <rect x="${pad.l}" y="${pad.t}" width="${w - pad.l - pad.r}" height="${h - pad.t - pad.b}" fill="transparent" id="hovArea"/></svg>`;
  const area = el.querySelector('#hovArea'), hov = el.querySelector('#hov');
  area.addEventListener('mousemove', (ev) => {
    const r = el.querySelector('svg').getBoundingClientRect();
    const t = ((ev.clientX - r.left) * (w / r.width) - pad.l) / (w - pad.l - pad.r) * maxX;
    let best = tl[0];
    for (const p of tl) if (Math.abs(p.t - t) < Math.abs(best.t - t)) best = p;
    hov.setAttribute('x1', X(best.t)); hov.setAttribute('x2', X(best.t)); hov.style.display = '';
    tip(`<b>${fmtT(best.t)}</b> · ${esc(best.role || '')}${best.task ? ' · task ' + best.task : ''}<br>prompt ${fmtK(best.prompt)} · completion ${fmtK(best.completion)}<br>total ${fmtK(best.prompt + best.completion)}`, ev.clientX, ev.clientY);
  });
  area.addEventListener('mouseleave', () => { tip(null); hov.style.display = 'none'; });
}

function hbars(el, items, label, fmtV, clickTask) {
  if (!items.length) return emptyChart(el, 'Nothing yet.');
  const total = items.reduce((a, b) => a + b.v, 0) || 1;
  const max = Math.max(...items.map((x) => x.v)) || 1;
  el.innerHTML = `<div class="hbars" style="padding-top:4px">${items.map((x, i) => {
    const task = clickTask && /^task (\d+)$/.exec(x.k);
    return `<div class="hbar ${task ? 'clickable' : ''}" ${task ? `data-task="${task[1]}"` : ''} title="${esc(label(x.k))}: ${esc(fmtV(x.v))}">
      <span class="lbl">${esc(label(x.k))}</span>
      <span class="trk"><i style="width:${(x.v / max) * 100}%;background:${COLORS[i % COLORS.length]}"></i></span>
      <span class="val">${fmtV(x.v)} · ${Math.round((x.v / total) * 100)}%</span></div>`;
  }).join('')}</div>`;
}
function phaseOrder(items) {
  const order = CFG.phases.map((p) => p.key);
  return items.sort((a, b) => order.indexOf(a.k) - order.indexOf(b.k));
}
function chartBreakdown() {
  const data = (M && M[breakdown]) || {};
  let items = Object.entries(data).map(([k, v]) => ({ k, v }));
  items = breakdown === 'by_station' ? phaseOrder(items) : items.sort((a, b) => b.v - a.v);
  const label = (k) => breakdown === 'by_station' ? phaseLabel(k) : breakdown === 'by_role' ? (ROLE_LABEL[k] || k) : k;
  hbars($('chBreakdown'), items, label, fmtK, breakdown === 'by_task');
}
function chartPhaseTime() {
  const data = (M && M.station_seconds) || {};
  const items = phaseOrder(Object.entries(data).filter(([, v]) => v > 0).map(([k, v]) => ({ k, v })));
  hbars($('chPhaseTime'), items, phaseLabel, fmtDur, false);
}
function renderEfficiency() {
  const s = S, u = s.usage || {}, total = u.total_tokens || 0;
  const b = s.baseline || {}, lt = s.last_tests || {};
  const newPassing = Math.max(0, (lt.passed || 0) - (b.passed || 0));
  const gates = (M && M.gates) || [];
  const firstTry = s.tasks.filter((t) => t.gates.length && t.gates[0].attempt === 1 && t.gates[0].ok).length;
  const promptShare = total ? (u.prompt_tokens || 0) / total : 0;
  const failed = gates.filter((g) => !g.ok).length;
  let advice = 'Healthy run.';
  if (promptShare > 0.75) advice = `${Math.round(promptShare * 100)}% of tokens are context sent to models. Sending fewer files per task is the biggest saving.`;
  else if (failed > gates.length / 2 && gates.length) advice = 'More than half of the gate runs failed. Better prompts or test visibility would save the retry tokens.';
  $('efficiency').innerHTML = `
    <div class="row"><span>Tokens per commit</span><b>${s.commits ? fmtK(total / s.commits) : '-'}</b></div>
    <div class="row"><span>Tokens per new passing test</span><b>${newPassing ? fmtK(total / newPassing) : '-'}</b></div>
    <div class="row"><span>Tasks passed on first try</span><b>${firstTry}<small style="color:var(--muted)"> / ${s.tasks.length}</small></b></div>
    <div class="row"><span>Gate runs failed</span><b>${failed}<small style="color:var(--muted)"> / ${gates.length}</small></b></div>
    <div class="tipline">${esc(advice)}</div>`;
}
let chartsKey = '';
function renderCharts(force) {
  const key = `${curRun}|${metricsAt}|${breakdown}`;
  if (force || key !== chartsKey) {
    chartsKey = key;
    chartTimeline();
    chartBreakdown();
    chartPhaseTime();
  }
  renderEfficiency();
}
function renderModels() {
  const rows = modelRows();
  const total = rows.reduce((a, r) => a + r.tok, 0) || 1;
  $('models').innerHTML = `<table><thead><tr><th>Model</th><th>Health</th>
    <th class="num">Calls</th><th class="num">Errors</th><th class="num">Avg latency</th><th class="num">Tokens</th><th>Share</th></tr></thead><tbody>
    ${rows.map((r) => `<tr title="${esc(r.name)}${r.roles.length ? ' · ' + esc(r.roles.join(', ')) : ''}"><td><b>${esc(shortModel(r.name))}</b> <span class="muted">${esc(r.name.split('/')[0])}</span></td>
      <td><span class="tag ${r.health || ''}">${r.healthText}</span></td>
      <td class="num">${r.m.calls}</td><td class="num">${r.m.errors}</td><td class="num">${r.m.avg_seconds != null ? r.m.avg_seconds + 's' : '-'}</td>
      <td class="num">${fmtK(r.tok)}</td><td><div class="share"><i style="width:${(r.tok / total) * 100}%"></i></div></td></tr>`).join('')}
    </tbody></table>`;
}

// ---------------------------------------------------------------- trail
function renderTrail() {
  const s = S;
  $('statusText').textContent = s.status_text || 'No status report yet.';
  $('reportText').textContent = s.report || '';
  $('reportText').classList.toggle('hidden', !s.report);
  $('reportHead').classList.toggle('hidden', !s.report);
  $('questions').textContent = (s.questions || '').trim() || 'No questions. The factory asks here when a task is stuck or only partly done.';
  $('answers').textContent = (s.answers || '').trim() || 'No answers sent yet.';
  $('git').innerHTML = (s.git || []).length ? `<table><thead><tr><th>Commit</th><th>Message</th></tr></thead><tbody>${s.git.map((line) => {
    const [sha, ...rest] = line.split(' ');
    const msg = rest.join(' ');
    const m = /task (\d+) /.exec(msg);
    return `<tr class="${m ? 'click' : ''}" ${m ? `data-task="${m[1]}"` : ''}><td><code style="color:var(--info)">${esc(sha)}</code></td><td>${esc(msg)}</td></tr>`;
  }).join('')}</tbody></table>` : '<div class="empty">No commits yet (or the repo copy was removed after the run).</div>';
  $('problem').innerHTML = `<div class="kv"><div>Repo</div><div><code>${esc(s.repo || '-')}</code></div><div>Run</div><div><code>${esc(s.run)}</code>${s.resumes ? ` · restarted ${s.resumes}×` : ''}</div></div>
    <pre class="box" style="margin-top:12px">${esc(s.problem || '-')}</pre>`;
  const a = s.analysis || {};
  $('analysis').innerHTML = a.summary ? `<h3>Analysis</h3><div class="kv">
      <div>Summary</div><div>${esc(a.summary)}</div>
      <div>Relevant files</div><div>${(a.relevant_files || []).map((f) => `<span class="tag info">${esc(f)}</span>`).join('') || '-'}</div>
      <div>Conventions</div><div><ul class="clean">${(a.conventions || []).map((c) => `<li>${esc(c)}</li>`).join('') || '-'}</ul></div>
      <div>Risks</div><div><ul class="clean">${(a.risks || []).map((c) => `<li>${esc(c)}</li>`).join('') || '-'}</ul></div>
    </div>` : '<div class="empty">The analyst has not reported yet.</div>';
}
function renderHistory(runs) {
  if (!runs.length) { $('history').innerHTML = '<div class="empty">No runs yet.</div>'; return; }
  const maxTok = Math.max(1, ...runs.map((r) => r.tokens || 0));
  $('history').innerHTML = `<table><thead><tr><th>Run</th><th>Status</th><th>Tasks</th><th>Tests</th><th class="num">Tokens</th><th></th><th class="num">Minutes</th><th>Problem</th></tr></thead><tbody>
    ${runs.map((r) => `<tr class="click" data-run="${esc(r.run)}"><td><code>${esc(r.run)}</code></td>
      <td><span class="tag ${r.status === 'done' ? 'ok' : r.status === 'running' ? 'info' : 'bad'}">${esc(r.status)}</span></td>
      <td>${r.done}/${r.tasks}${r.partial ? ` <span class="tag warn">${r.partial} partial</span>` : ''}${r.stuck ? ` <span class="tag bad">${r.stuck} stuck</span>` : ''}</td>
      <td>${r.tests ? `${r.tests.passed}/${r.tests.total}` : '-'}</td>
      <td class="num">${fmtK(r.tokens)}</td><td style="width:110px"><div class="share"><i style="width:${(r.tokens / maxTok) * 100}%"></i></div></td>
      <td class="num">${r.minutes}</td><td class="muted">${esc(r.problem)}</td></tr>`).join('')}</tbody></table>`;
}

// ---------------------------------------------------------------- drawer
function openDrawer(title, html) {
  $('drawerTitle').innerHTML = title;
  $('drawerBody').innerHTML = html;
  $('drawer').classList.add('open');
  $('drawer').setAttribute('aria-hidden', 'false');
  $('scrim').classList.remove('hidden');
}
function closeDrawer() {
  $('drawer').classList.remove('open');
  $('drawer').setAttribute('aria-hidden', 'true');
  $('scrim').classList.add('hidden');
}
function diffHtml(text) {
  return text.split('\n').map((l) => {
    let c = '';
    if (l.startsWith('+++') || l.startsWith('---') || l.startsWith('diff --git')) c = 'file';
    else if (l.startsWith('+')) c = 'add';
    else if (l.startsWith('-')) c = 'del';
    else if (l.startsWith('@@')) c = 'hunk';
    return `<div class="${c}">${esc(l) || ' '}</div>`;
  }).join('');
}
// ---------------------------------------------------------------- readable drawer (presentation only)
// The data is the same as before; it is turned into sentences, lists and "expected / got", and the raw text and
// JSON stay one click away under "Show raw".
function prettyTest(id) {
  // "tests/test_task_2.py::test_ac_13_prevents_fourth_active_loan" -> {ac: "AC-13", name: "prevents fourth active loan"}
  const [file, rest] = String(id).includes('::') ? String(id).split('::') : ['', String(id)];
  let name = rest.split(' > ').pop().replace(/\[.*\]$/, '');
  const m = name.match(/^(?:test_?)?ac[-_ ]?(\d+)[-_ ]*/i) || rest.match(/\bAC[-_ ]?(\d+)\b/i);
  const ac = m ? 'AC-' + m[1] : '';
  name = name.replace(/^(?:test_?)?ac[-_ ]?\d+[-_ ]*/i, '').replace(/^test_?/i, '').replace(/[_]+/g, ' ').trim();
  name = name.replace(/([a-z])([A-Z])/g, '$1 $2').toLowerCase();
  return { ac, name: name || rest, file: file.split('/').pop() };
}
function testList(ids, cls) {
  if (!ids || !ids.length) return '';
  return `<ul class="tests">${ids.map((t) => { const p = prettyTest(t);
    return `<li class="${cls}"><span class="mark">${cls === 'ok' ? '✓' : '✗'}</span>${p.ac ? `<span class="tag info">${esc(p.ac)}</span>` : ''}<span>${esc(p.name)}</span><span class="muted small"> · ${esc(p.file)}</span></li>`; }).join('')}</ul>`;
}
function whyLines(text) {
  // the few lines that say what went wrong, in words: "expected 201, got 422", error names, missing names
  const out = [], seen = new Set();
  const add = (s) => { s = s.trim(); if (s && !seen.has(s) && out.length < 6) { seen.add(s); out.push(s); } };
  for (const raw of String(text || '').split('\n')) {
    const l = raw.replace(/^\s*[E>]\s+/, '').trim();
    let m;
    if ((m = l.match(/^assert (\S+) == (\S+)$/))) add(`Expected ${m[2]}, got ${m[1]}`);
    else if ((m = l.match(/Expected:?\s*(.+?)\s*(?:Received|got):?\s*(.+)$/i))) add(`Expected ${m[1]}, got ${m[2]}`);
    else if ((m = l.match(/expected (.+?) to (?:be|equal|deeply equal) (.+)$/i))) add(`Expected ${m[2]}, got ${m[1]}`);
    else if ((m = l.match(/(Unable to find an? [^.]{0,120})/))) add(m[1]);
    else if ((m = l.match(/((?:Import|Syntax|Type|Reference|Key|Attribute|Name|Value|Validation|ResponseValidation)Error:?[^\n]{0,140})/))) add(m[1]);
    else if ((m = l.match(/(Cannot find module [^\n]{0,120}|Invalid Chai property: \w+)/))) add(m[1]);
    else if (/^(Request too large|Rate limit|ModuleNotFoundError)/i.test(l)) add(l.slice(0, 160));
  }
  return out;
}
function sourceBlocks(text) {
  const i = String(text || '').indexOf('What the failing tests do');
  if (i < 0) return '';
  const body = text.slice(i).split('\n').slice(1).join('\n').trim();
  return body ? `<details><summary>The failing test's code</summary><pre class="box">${esc(body)}</pre></details>` : '';
}
function retryHtml(text) {
  const t = String(text || '');
  const failing = [...t.matchAll(/^- (\S+::.+)$/gm)].map((m) => m[1]);
  const regress = (t.split('regressions):')[1] || '').split('\n\n')[0].split('\n').map((x) => x.replace(/\s+<-.*$/, '').trim()).filter((x) => x.includes('::'));
  const why = whyLines(t);
  const parts = [];
  if (regress.length) parts.push(`<div class="say bad">Broke ${regress.length} test${regress.length > 1 ? 's' : ''} that passed before:</div>${testList(regress, 'bad')}`);
  if (failing.length) parts.push(`<div class="say">Still failing:</div>${testList(failing, 'bad')}`);
  if (/Build errors/.test(t)) parts.push('<div class="say bad">The code did not build.</div>');
  if (/Lint errors/.test(t)) parts.push('<div class="say warn">Lint found errors in the changed lines.</div>');
  if (/THE EXISTING TESTS WIN/.test(t)) parts.push('<div class="say warn">Guard: the app\'s own tests must pass again before anything else.</div>');
  if (why.length) parts.push(`<div class="say">Why:</div><ul class="why">${why.map((w) => `<li>${esc(w)}</li>`).join('')}</ul>`);
  parts.push(sourceBlocks(t));
  parts.push(`<details><summary>Show raw</summary><pre class="box small">${esc(t)}</pre></details>`);
  return parts.join('');
}
function diffFiles(text) {
  // "git show --stat --patch" -> one row per file (+added / -removed), each file's diff folded
  const chunks = String(text || '').split(/^(?=diff --git )/m);
  const head = chunks.shift() || '';
  const msg = ((head.match(/^\s{4}(.+)$/m) || [])[1] || '').trim();
  const files = chunks.map((c) => {
    const name = (c.match(/^diff --git a\/(\S+) b\/(\S+)/) || [])[2] || '?';
    const add = (c.match(/^\+(?!\+\+)/gm) || []).length, del = (c.match(/^-(?!--)/gm) || []).length;
    const isNew = /^new file mode/m.test(c), isTest = /(^|\/)(tests?|__tests__)\/|\.(test|spec)\.|(^|\/)test_/.test(name);
    return `<details class="file"><summary><span class="fname">${esc(name)}</span>${isNew ? '<span class="tag ok">new</span>' : ''}${isTest ? '<span class="tag info">test</span>' : ''}<span class="plus">+${add}</span><span class="minus">−${del}</span></summary><div class="diff">${diffHtml(c)}</div></details>`;
  });
  return `${msg ? `<div class="say">“${esc(msg)}”</div>` : ''}${files.join('') || '<div class="empty">No file changes.</div>'}`;
}
function taskStory(t, d) {
  const tries = d.attempts.length, last = d.attempts[tries - 1] || {}, g = last.gate || {};
  if (t.status === 'done') return `Done on try ${tries || 1}${g.total ? ` · ${g.passed} of ${g.total} tests pass` : ''}${t.sha ? ` · commit ${esc(String(t.sha).slice(0, 7))}` : ''}.`;
  if (t.status === 'partial' || t.status === 'unverified') return `Partly done after ${tries} tr${tries === 1 ? 'y' : 'ies'}: ${g.failing || 'some'} of its new tests still fail; the rest of the run went on.`;
  if (t.status === 'stuck') return `Stopped after ${tries} tr${tries === 1 ? 'y' : 'ies'}: ${g.regressions ? 'it kept breaking tests that passed before' : 'it could not get its tests to pass'}. Its changes were undone.`;
  if (t.status === 'working' || t.status === 'building') return `Working on it: try ${tries || 1}.`;
  return 'Waiting for its turn.';
}

async function openTask(id) {
  openDrawer(`Task ${id}`, '<div class="muted">Loading…</div>');
  let d;
  try { d = await getJSON(`/api/task/${id}?${runQ()}`); } catch (e) { $('drawerBody').innerHTML = '<div class="empty">Could not load this task.</div>'; return; }
  const t = d.task;
  const att = d.attempts.map((a) => {
    const g = a.gate;
    const okCls = g ? (g.ok ? 'ok' : 'bad') : (a.edit_errors ? 'bad' : '');
    return `<div class="attempt ${okCls}"><div class="attempt-h"><span>Try ${a.attempt}</span><span class="muted">${fmtK(a.tokens)} tokens</span></div>
      <div class="flow">${attemptFlow(a, t.status === 'working' && a.attempt === t.attempts)}</div>
      ${g ? `<div class="say ${g.ok ? 'ok' : ''}" style="margin-top:6px">${g.ok ? '✓ All checks passed' : esc(gateWhy(g))} · ${g.passed} of ${g.total} tests pass${a.model ? ` · model ${esc(a.model)}` : ''}</div>` : ''}
      ${a.edit_errors ? `<div style="margin-top:10px"><div class="section-t">Edit errors</div><ul class="clean">${a.edit_errors.map((x) => `<li>${esc(x)}</li>`).join('')}</ul></div>` : ''}
      ${a.review && a.review.problems && a.review.problems.length ? `<div style="margin-top:10px"><div class="section-t">Reviewer said</div><ul class="clean">${a.review.problems.map((x) => `<li>${esc(x)}</li>`).join('')}</ul></div>` : ''}
      ${a.retry ? `<div style="margin-top:10px"><div class="section-t">What went wrong (sent to the next try)</div>${retryHtml(a.retry)}</div>` : ''}</div>`;
  }).join('') || '<div class="empty">No build attempts yet.</div>';
  const diffs = d.diffs.length ? d.diffs.map((x) => `<div class="section-t">What changed · commit ${esc(x.sha)}</div>${diffFiles(x.text)}`).join('')
    : '<div class="empty">No commits for this task (or the repo copy is gone).</div>';
  openDrawer(`Task ${t.id} · <span class="status ${t.status}" style="vertical-align:3px">${t.status}</span>`, `
    <div><div style="font:700 17px var(--font-head)">${esc(t.title)}</div>
      <div class="say" style="margin-top:6px">${taskStory(t, d)}</div>
      ${t.partial ? `<div class="tag warn" style="margin-top:8px">${esc(t.partial)}</div>` : ''}${t.stuck ? `<div class="tag bad" style="margin-top:8px">${esc(t.stuck)}</div>` : ''}</div>
    <div class="kv">
      <div>Acceptance criteria</div><div><ul class="clean">${(t.criteria || []).map((c) => `<li>${esc(c)}</li>`).join('') || '-'}</ul></div>
      <div>Files</div><div>${(t.files || []).map((f) => `<span class="tag info">${esc(f)}</span>`).join('') || '-'}</div>
      <div>Tests written</div><div>${(t.test_files || []).map((f) => `<span class="tag ok">${esc(f)}</span>`).join('') || '-'}</div>
      <div>Usage</div><div>${fmtK(t.tokens)} tokens in ${t.calls} model calls · ${t.attempts} tr${t.attempts === 1 ? 'y' : 'ies'}</div>
    </div>
    <div><div class="section-t">Tries</div><div style="display:grid;gap:10px">${att}</div></div>
    <div>${diffs}</div>
    <details><summary class="muted" style="cursor:pointer">All ${d.events.length} events of this task</summary>
      <div class="evlist">${d.events.map((e) => { const f = fmtEvent(e); return `<div class="ev ${f.c}" style="cursor:default"><span class="t">${esc(String(e.ts || '').slice(11, 19))}</span><span class="i">${f.i}</span><span class="m">${f.h}</span></div>`; }).join('')}</div>
      <details><summary class="muted">Show raw</summary><pre class="box small" style="max-height:400px">${esc(d.events.map((e) => JSON.stringify(e)).join('\n'))}</pre></details></details>`);
}
function openEvent(idx) {
  const e = EVENTS.find((x) => x.idx === idx);
  if (!e) return;
  const f = fmtEvent(e);
  const long = e.why || e.error || (e.problems ? e.problems.join('\n') : '') || e.summary || '';
  openDrawer(`${esc(String(e.type || '').replace(/_/g, ' '))} <span class="muted">${esc(String(e.ts || '').slice(11, 19))}</span>`, `
    <div class="ev ${f.c}" style="cursor:default"><span class="t"></span><span class="i">${f.i}</span><span class="m">${f.h}</span></div>
    ${e.task ? `<div><button class="btn btn-ghost" data-task="${e.task}">Open task ${e.task}</button></div>` : ''}
    ${e.failing_tests && e.failing_tests.length ? `<div><div class="section-t">Failing tests</div>${testList(e.failing_tests, 'bad')}</div>` : ''}
    ${e.regressed_tests && e.regressed_tests.length ? `<div><div class="section-t">Broke tests that passed before</div>${testList(e.regressed_tests, 'bad')}</div>` : ''}
    ${long ? `<div><div class="section-t">In plain words</div>${e.why ? retryHtml(long) : `<div class="say">${esc(long)}</div>`}</div>` : ''}
    <details><summary class="muted">Show raw event</summary><pre class="box small">${esc(JSON.stringify(e, null, 2))}</pre></details>`);
}

// ---------------------------------------------------------------- views
function setView(v, push = true) {
  if (!VIEWS.includes(v)) v = 'live';
  view = v;
  document.querySelectorAll('#viewNav button').forEach((b) => b.classList.toggle('on', b.dataset.v === v));
  VIEWS.forEach((x) => $('view-' + x).classList.toggle('hidden', x !== v));
  if (push && location.hash !== '#' + v) history.replaceState(null, '', '#' + v);
  if (v === 'trail') loadRuns();
  if (S) {
    if (v === 'insights') { renderCharts(true); renderModels(); } else render(true);
  }
}
function openTab(name) {
  document.querySelectorAll('.tab').forEach((t) => t.classList.toggle('on', t.dataset.t === name));
  document.querySelectorAll('.tabpane').forEach((p) => p.classList.toggle('hidden', p.id !== 'tab-' + name));
  if (name === 'history') loadRuns();
}

// ---------------------------------------------------------------- wiring
document.addEventListener('click', (ev) => {
  const go = ev.target.closest('[data-goto]');
  if (go) { setView(go.dataset.goto); return; }
  const task = ev.target.closest('[data-task]');
  if (task) { openTask(Number(task.dataset.task)); return; }
  const e = ev.target.closest('[data-ev]');
  if (e) { openEvent(Number(e.dataset.ev)); return; }
  const run = ev.target.closest('[data-run]');
  if (run) { selectRun(run.dataset.run); setView('live'); }
});
$('viewNav').addEventListener('click', (ev) => { const b = ev.target.closest('button'); if (b) setView(b.dataset.v); });
window.addEventListener('hashchange', () => setView(location.hash.slice(1), false));
document.addEventListener('keydown', (ev) => {
  if (ev.key === 'Escape') { if (openModalEl()) closeModal(openModalEl()); else closeDrawer(); return; }
  const typing = ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName);
  if (typing || ev.ctrlKey || ev.metaKey || ev.altKey || openModalEl()) return;
  const i = ['1', '2', '3'].indexOf(ev.key);
  if (i >= 0) setView(VIEWS[i]);
});
$('filters').addEventListener('click', (ev) => {
  const b = ev.target.closest('.chip'); if (!b) return;
  filter = b.dataset.f;
  document.querySelectorAll('#filters .chip').forEach((c) => c.classList.toggle('on', c === b));
  renderTimeline();
});
$('breakdownTabs').addEventListener('click', (ev) => {
  const b = ev.target.closest('.chip'); if (!b) return;
  breakdown = b.dataset.b;
  document.querySelectorAll('#breakdownTabs .chip').forEach((c) => c.classList.toggle('on', c === b));
  chartBreakdown();
});
$('tabs').addEventListener('click', (ev) => { const b = ev.target.closest('.tab'); if (b) openTab(b.dataset.t); });
function selectRun(run) {
  selRun = run || null;
  $('runPicker').value = run || '';
  curRun = null;
  poll();
}
$('runPicker').addEventListener('change', (ev) => selectRun(ev.target.value));
$('followLatest').addEventListener('click', () => selectRun(''));
$('drawerClose').addEventListener('click', closeDrawer);
$('scrim').addEventListener('click', closeDrawer);

// attention banner
$('banner').querySelector('.banner-text').addEventListener('click', () => { setView('trail'); openTab('questions'); });
$('banner').querySelector('.banner-text').style.cursor = 'pointer';
async function sendAnswer(text, after) {
  text = text.trim();
  if (!text) return;
  const r = await post('/api/answer', { text });
  if (r.ok) { after(); toast('<b>Answer sent</b><br>The builder reads it on its next try.', 'ok'); poll(); }
  else toast(esc(r.error), 'bad');
}
$('bannerSend').addEventListener('click', () => sendAnswer($('bannerAnswer').value, () => {
  $('bannerAnswer').value = '';
  localStorage.setItem('dismissedQ', $('banner').dataset.key || '');
  $('banner').classList.add('hidden');
}));
$('bannerAnswer').addEventListener('keydown', (ev) => { if (ev.key === 'Enter') $('bannerSend').click(); });
$('bannerDismiss').addEventListener('click', () => {
  localStorage.setItem('dismissedQ', $('banner').dataset.key || '');
  $('banner').classList.add('hidden');
});
$('btnAnswer').addEventListener('click', () => sendAnswer($('answer').value, () => { $('answer').value = ''; }));

// popups: focus moves in on open and back on close, Tab stays inside, Esc / x / backdrop close.
const openModalEl = () => document.querySelector('.modal:not(.hidden)');
let modalOpener = null;
function openModal(id) {
  const m = $(id);
  modalOpener = document.activeElement;
  m.classList.remove('hidden');
  m.querySelector('.modal-body').scrollTop = 0;
  const first = m.querySelector('.modal-body textarea, .modal-body input');
  if (first) first.focus();
}
function closeModal(m) {
  m.classList.add('hidden');
  if (modalOpener && document.contains(modalOpener)) modalOpener.focus();
  modalOpener = null;
}
// A backdrop click must not throw away a pasted problem statement.
const modalDirty = (m) => [...m.querySelectorAll('textarea, input:not([type=number])')].some((el) => el.value.trim());
document.querySelectorAll('.modal').forEach((m) => {
  m.addEventListener('click', (ev) => {
    if (ev.target.closest('[data-close]') || (ev.target === m && !modalDirty(m))) closeModal(m);
  });
  m.addEventListener('keydown', (ev) => {
    if (ev.key !== 'Tab') return;
    const f = [...m.querySelectorAll('button, input, select, textarea, summary')].filter((el) => !el.disabled && el.offsetParent);
    if (!f.length) return;
    const [a, z] = [f[0], f[f.length - 1]];
    if (ev.shiftKey && document.activeElement === a) { ev.preventDefault(); z.focus(); }
    else if (!ev.shiftKey && document.activeElement === z) { ev.preventDefault(); a.focus(); }
  });
});
// Disable the button while the request is in flight, so a double click can't start two runs.
async function whileSending(btn, label, fn) {
  if (btn.disabled) return;
  const text = btn.textContent;
  btn.disabled = true; btn.textContent = label;
  try { await fn(); } finally { btn.disabled = false; btn.textContent = text; }
}

// start / stop / restart
function fillStackOptions() {
  const cat = CFG.catalog || [];
  const opts = (kind) => '<option value="auto">Auto</option><option value="none">None</option>' + cat
    .filter((s) => s.kind === kind)
    .map((s) => `<option value="${esc(s.id)}" ${s.ready ? '' : 'disabled'}>${esc(s.id)}${s.ready ? '' : ' (not built yet)'}</option>`).join('');
  $('optBackend').innerHTML = opts('backend');
  $('optFrontend').innerHTML = opts('frontend');
}
$('btnStart').addEventListener('click', async () => {
  if ($('btnStart').dataset.mode === 'stop') {
    if (!confirm('Stop the factory? This counts as a human intervention. Half-finished work is dropped; Restart resumes from the last safe commit.')) return;
    const r = await post('/api/stop');
    toast(r.ok ? '<b>Factory stopping</b><br>It stops at the next safe point (between steps).' : esc(r.error), r.ok ? 'warn' : 'bad');
    return;
  }
  fillStackOptions();
  $('startMsg').textContent = '';
  openModal('startModal');
});
$('startCancel').addEventListener('click', () => closeModal($('startModal')));
$('startGo').addEventListener('click', () => whileSending($('startGo'), 'Starting…', async () => {
  $('startMsg').textContent = '';
  if (!$('problemInput').value.trim()) { $('startMsg').textContent = 'Paste the problem statement first.'; $('problemInput').focus(); return; }
  const options = {
    app_name: $('optAppName').value.trim(), backend: $('optBackend').value, frontend: $('optFrontend').value,
    database: $('optDatabase').value, auth: $('optAuth').value,
    minutes: $('optMinutes').value, max_attempts: $('optAttempts').value,
    deadline: $('optDeadline').value.trim(), push: $('optPush').value, ui_library: $('optUiLibrary').value,
    issues: $('optIssues').value,
  };
  const r = await post('/api/start', { repo: $('repo').value, problem: $('problemInput').value, options });
  if (!r.ok) { $('startMsg').textContent = r.error; return; }
  closeModal($('startModal'));
  toast(`<b>Run ${esc(r.run)} started</b>`, 'ok');
  selectRun('');
  setView('live');
  loadRuns();
}));
$('btnChange').addEventListener('click', () => {
  $('changeMsg').textContent = '';
  openModal('changeModal');
});
$('changeCancel').addEventListener('click', () => closeModal($('changeModal')));
$('changeGo').addEventListener('click', () => whileSending($('changeGo'), 'Sending…', async () => {
  $('changeMsg').textContent = '';
  if (!$('changeInput').value.trim()) { $('changeMsg').textContent = 'Paste the change first.'; $('changeInput').focus(); return; }
  const r = await post('/api/change', { text: $('changeInput').value });
  if (!r.ok) { $('changeMsg').textContent = r.error; return; }
  closeModal($('changeModal'));
  $('changeInput').value = '';
  toast(`<b>Change request ${esc(r.n)} sent</b><br>${esc(r.note || '')}`, 'ok');
}));
// ---------------------------------------------------------------- Attach PDF (problem statement, change request)
// The PDF's text is read on the server (0 tokens) and put in the box, to check and edit before Start / Send.
function attachPdf(btnId, fileId, boxId, msgId, noteId) {
  $(btnId).addEventListener('click', () => $(fileId).click());
  $(fileId).addEventListener('change', async () => {
    const f = $(fileId).files[0];
    $(fileId).value = '';                                   // the same file can be chosen again
    if (!f) return;
    $(msgId).textContent = '';
    $(noteId).textContent = `Reading ${f.name}…`;
    const data = await new Promise((ok, bad) => {
      const rd = new FileReader();
      rd.onload = () => ok(String(rd.result).split(',')[1] || '');
      rd.onerror = () => bad(rd.error);
      rd.readAsDataURL(f);
    }).catch(() => null);
    const fail = (why) => { $(noteId).textContent = ''; $(msgId).textContent = why; };     // red line: errors only
    if (data === null) { fail(`Could not open ${f.name}.`); return; }
    const r = await post('/api/extract-pdf', { name: f.name, data_base64: data }).catch(() => ({ ok: false, error: 'The factory did not answer. Try again.' }));
    if (!r.ok) { fail(r.error); return; }
    const box = $(boxId);
    box.value = box.value.trim() ? `${box.value.trimEnd()}\n\n--- from ${f.name} ---\n${r.text}` : r.text;
    $(noteId).textContent = `${r.pages} page${r.pages === 1 ? '' : 's'}, ${r.chars} characters read from ${f.name}. Check the text above.`;
    box.focus();
  });
}
attachPdf('problemPdfBtn', 'problemPdf', 'problemInput', 'startMsg', 'problemPdfNote');
attachPdf('changePdfBtn', 'changePdf', 'changeInput', 'changeMsg', 'changePdfNote');
$('btnRestart').addEventListener('click', async () => {
  if (!confirm('Restart the latest run from its last safe commit?')) return;
  const r = await post('/api/restart');
  toast(r.ok ? '<b>Resuming the run</b>' : esc(r.error), r.ok ? 'ok' : 'bad');
});
$('btnCopy').addEventListener('click', async () => {
  try { await navigator.clipboard.writeText($('statusText').textContent); toast('Status report copied', 'ok'); } catch (e) { toast('Copy failed', 'bad'); }
});
// Theme toggle: shows the theme you would switch to (moon in light, sun in dark).
const ICON_MOON = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>';
const ICON_SUN = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>';
function setThemeIcon() {
  const dark = document.documentElement.dataset.theme === 'dark';
  const label = dark ? 'Switch to light theme' : 'Switch to dark theme';
  $('btnTheme').innerHTML = dark ? ICON_SUN : ICON_MOON;
  $('btnTheme').title = label;
  $('btnTheme').setAttribute('aria-label', label);
}
$('btnTheme').addEventListener('click', () => {
  const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  document.documentElement.dataset.theme = next;
  localStorage.setItem('theme', next);
  setThemeIcon();
  if (S && view === 'insights') renderCharts(true);
});

// Panels are re-rendered every poll. Only touch the DOM when the HTML actually changed, so hover,
// text selection and clicks are not interrupted by the 2-second refresh.
(function guardPanels() {
  const desc = Object.getOwnPropertyDescriptor(Element.prototype, 'innerHTML');
  ['pipeline', 'vitals', 'tasks', 'now', 'modelsMini', 'efficiency', 'models', 'analysis', 'git', 'problem', 'history'].forEach((id) => {
    const el = $(id);
    Object.defineProperty(el, 'innerHTML', {
      get() { return desc.get.call(el); },
      set(v) { if (v !== el._lastHTML) { el._lastHTML = v; desc.set.call(el, v); } },
    });
  });
})();
let resizeT = null;
window.addEventListener('resize', () => { clearTimeout(resizeT); resizeT = setTimeout(() => { if (S && M && view === 'insights') renderCharts(true); }, 150); });

(async function init() {
  localStorage.removeItem('big');               // projector mode (A+) was removed; drop its saved setting
  setThemeIcon();
  try { CFG = await getJSON('/api/config'); } catch (e) { /* defaults */ }
  if (CFG.team_display) $('teamName').textContent = CFG.team_display;
  if ($('optPush')) $('optPush').value = CFG.push_default ? 'yes' : '';
  setView(location.hash.slice(1) || 'live', false);
  await loadRuns();
  await poll();
  setInterval(poll, 2000);
  setInterval(loadRuns, 15000);
})();
