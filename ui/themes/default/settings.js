/* Settings panel (gear beside the theme switch). Sections:
 *   Run, Quality, Agents      -> /api/settings (core/ui_settings.py: whitelisted fields, saved to config/ui-overrides.yaml)
 *   Providers & keys          -> /api/providers, /api/keys (core/local_models.py: keys in .env, providers in config/local.yaml)
 *   Models & chains           -> /api/chains, /api/models
 * Keys are typed into a password field, sent once, and never come back: the screen only shows "set" + last 4 characters.
 * Uses dashboard.js helpers: $, esc, getJSON, toast. */
(() => {
  const ICON_GEAR = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/></svg>';
  const SECTIONS = [
    { id: 'run', label: 'Run', hint: 'Time, tries, tokens and defaults for new runs' },
    { id: 'quality', label: 'Quality', hint: 'Checks, review, UI library and asking a person' },
    { id: 'agents', label: 'Agents', hint: 'Model chain and temperature per agent' },
    { id: 'providers', label: 'Providers & keys', hint: 'Model providers and their API keys (stored in .env)' },
    { id: 'chains', label: 'Models & chains', hint: 'Which models each chain tries, in order' },
    { id: 'git', label: 'Git & GitHub', hint: 'Token for private repos and push, commit name (stored in .env)' },
  ];
  const groupOf = (p) => p.startsWith('agents.') ? 'agents'
    : /^factory\.(quality|human_help)\./.test(p) ? 'quality' : 'run';
  let current = 'run';
  let data = { fields: [] };
  let pending = {};

  // ---------------------------------------------------------------- shell
  const btn = document.createElement('button');
  btn.className = 'btn btn-ghost icon';
  btn.id = 'btnSettings';
  btn.title = 'Settings';
  btn.setAttribute('aria-label', 'Settings');
  btn.innerHTML = ICON_GEAR;
  const theme = $('btnTheme');
  theme.parentNode.insertBefore(btn, theme);

  const panel = document.createElement('div');
  panel.className = 'set-scrim hidden';
  panel.id = 'settingsPanel';
  panel.innerHTML = `
    <section class="set-panel" role="dialog" aria-modal="true" aria-labelledby="setTitle">
      <header class="set-head"><h2 id="setTitle">Settings</h2>
        <span class="set-live hidden" id="setLive">A run is going: changes apply from the next run</span>
        <button class="modal-x" type="button" id="setClose" aria-label="Close" title="Close (Esc)">&times;</button></header>
      <div class="set-main">
        <nav class="set-nav" aria-label="Settings sections">${SECTIONS.map((s) =>
          `<button type="button" data-sec="${s.id}"><b>${s.label}</b><span>${s.hint}</span></button>`).join('')}</nav>
        <div class="set-body" id="setBody"></div>
      </div>
      <footer class="set-foot hidden" id="setFoot"><span id="setDirty"></span>
        <button class="btn btn-ghost" type="button" id="setDiscard">Discard</button>
        <button class="btn btn-primary" type="button" id="setSave">Save changes</button></footer>
    </section>`;
  document.body.appendChild(panel);

  const open = async (sec) => {
    panel.classList.remove('hidden');
    await show(sec || current);
    panel.querySelector(`[data-sec="${current}"]`).focus();
  };
  const close = () => {
    if (Object.keys(pending).length && !confirm('Discard unsaved settings?')) return;
    pending = {};
    panel.classList.add('hidden');
    btn.focus();
  };
  btn.addEventListener('click', () => open());
  $('setClose').addEventListener('click', close);
  panel.addEventListener('click', (ev) => { if (ev.target === panel) close(); });
  document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && !panel.classList.contains('hidden')) close(); });
  panel.querySelectorAll('[data-sec]').forEach((b) => b.addEventListener('click', () => show(b.dataset.sec)));
  $('setDiscard').addEventListener('click', () => { pending = {}; show(current); });
  $('setSave').addEventListener('click', save);

  let showing = 0;                                   // only the latest click may draw (fast clicks, slow loads)
  async function show(sec) {
    const me = ++showing;
    current = sec;
    panel.querySelectorAll('[data-sec]').forEach((b) => b.classList.toggle('on', b.dataset.sec === sec));
    $('setBody').innerHTML = '<div class="set-empty">Loading…</div>';
    try {
      if (sec === 'providers') await renderProviders(me);
      else if (sec === 'chains') await renderChains(me);
      else if (sec === 'git') await renderGit(me);
      else await renderFields(sec, me);
    } catch (e) {
      if (me === showing) $('setBody').innerHTML = `<div class="set-empty">Could not load this section (${esc(e.message)}).</div>`;
    }
    footer();
  }
  const stale = (me) => me !== undefined && me !== showing;

  function footer() {
    const n = Object.keys(pending).length;
    $('setFoot').classList.toggle('hidden', !n);
    $('setDirty').textContent = n ? `${n} unsaved change${n > 1 ? 's' : ''}` : '';
  }

  // ---------------------------------------------------------------- whitelisted settings (Run, Quality, Agents)
  async function renderFields(sec, me) {
    const got = await getJSON('/api/settings');
    if (stale(me)) return;
    data = got;
    $('setLive').classList.toggle('hidden', !data.run_live);
    const fields = data.fields.filter((f) => groupOf(f.path) === sec);
    if (sec === 'agents') {
      const byAgent = {};
      fields.forEach((f) => { (byAgent[f.agent] = byAgent[f.agent] || []).push(f); });
      $('setBody').innerHTML = `<p class="set-lead">Each agent walks its model chain in order. Edit the chains themselves under <a href="#" data-go="chains">Models &amp; chains</a>.</p>`
        + Object.entries(byAgent).map(([a, fs]) => `<div class="set-card"><h3 class="set-agent">${esc(a.replace('_', ' '))}</h3><div class="set-grid">${fs.map(fieldHtml).join('')}</div></div>`).join('');
    } else {
      const sub = {};
      fields.forEach((f) => { const k = f.path.split('.')[1]; (sub[k] = sub[k] || []).push(f); });
      const titles = { budgets: 'Time and budgets', defaults: 'Defaults for new apps', control: 'Control screen', quality: 'Checks', human_help: 'Asking a person', addons: 'Add-ons' };
      $('setBody').innerHTML = Object.entries(sub).map(([k, fs]) =>
        `<div class="set-card"><h3>${titles[k] || k}</h3><div class="set-grid">${fs.map(fieldHtml).join('')}</div></div>`).join('')
        + `<p class="set-note">Saved to <code>config/ui-overrides.yaml</code> on this machine (never committed). The YAML files stay as they are; "Reset" returns a field to the file's value.</p>`;
    }
    bindFields();
  }

  function fieldHtml(f) {
    const id = 'sf_' + f.path.replace(/\W/g, '_');
    const v = f.path in pending ? pending[f.path] : f.value;
    let input;
    if (f.type === 'bool') {
      input = `<label class="set-switch"><input type="checkbox" id="${id}" data-path="${f.path}" ${v ? 'checked' : ''}><span></span></label>`;
    } else if (f.type === 'choice' && f.choices) {
      input = `<select id="${id}" data-path="${f.path}">${f.choices.map((c) => `<option ${String(c) === String(v) ? 'selected' : ''}>${esc(c)}</option>`).join('')}</select>`;
    } else {
      const num = f.type === 'int' || f.type === 'float';
      input = `<input id="${id}" data-path="${f.path}" ${num ? `type="number" step="${f.type === 'int' ? 1 : 0.05}" min="${f.min}" max="${f.max}"` : 'type="text"'} value="${esc(v ?? '')}">`;
    }
    return `<div class="set-field ${f.changed ? 'changed' : ''}">
      <label for="${id}">${esc(f.label)}${f.changed ? ` <button type="button" class="linkbtn set-reset" data-reset="${f.path}" title="Back to the file's value (${esc(f.default)})">Reset</button>` : ''}</label>
      ${input}<small>${esc(f.hint || '')}</small></div>`;
  }

  function bindFields() {
    $('setBody').querySelectorAll('[data-path]').forEach((el) => el.addEventListener('change', () => {
      const f = data.fields.find((x) => x.path === el.dataset.path);
      const v = el.type === 'checkbox' ? el.checked : el.type === 'number' ? Number(el.value) : el.value;
      if (String(v) === String(f.value)) delete pending[f.path]; else pending[f.path] = v;
      footer();
    }));
    $('setBody').querySelectorAll('[data-reset]').forEach((b) => b.addEventListener('click', async () => {
      await fetch('/api/settings?path=' + encodeURIComponent(b.dataset.reset), { method: 'DELETE' });
      delete pending[b.dataset.reset];
      toast('Reset to the file value', 'ok');
      show(current);
    }));
    $('setBody').querySelectorAll('[data-go]').forEach((a) => a.addEventListener('click', (ev) => { ev.preventDefault(); show(a.dataset.go); }));
  }

  async function save() {
    const r = await fetch('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ changes: pending }) });
    if (!r.ok) {
      const d = await r.json().catch(() => ({}));
      const errs = (d.detail && d.detail.errors) || {};
      toast('Not saved: ' + esc(Object.entries(errs).map(([p, m]) => `${p.split('.').pop()} ${m}`).join('; ') || r.status), 'bad');
      return;
    }
    pending = {};
    toast('Settings saved: they apply from the next run', 'ok');
    show(current);
  }

  // ---------------------------------------------------------------- providers & keys
  async function api(method, url, body) {
    const r = await fetch(url, { method, headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error((d.detail && (d.detail.message || d.detail)) || r.status);
    return d;
  }

  async function renderProviders(me) {
    const d = await getJSON('/api/providers');
    if (stale(me)) return;
    $('setBody').innerHTML = `
      <p class="set-lead">API keys are written to <code>.env</code> on this machine (git-ignored, never committed or shown again).
      A key is readable only while you type it; afterwards the screen shows its last 4 characters. Extra keys for the same
      provider add speed and daily allowance: the same models on the next key are tried when one key is busy.</p>
      ${d.providers.map(providerCard).join('')}
      <details class="set-card set-add"><summary>Add a provider (any OpenAI-compatible API)</summary>
        <form class="set-grid" id="provForm">
          <div class="set-field"><label for="provName">Name</label><input id="provName" required pattern="[a-z][a-z0-9_-]{1,23}" placeholder="e.g. together"><small>Lower case; used in chains as name:model.</small></div>
          <div class="set-field"><label for="provUrl">Base URL</label><input id="provUrl" required type="url" placeholder="https://api.example.com/v1"><small>The OpenAI-compatible endpoint (ends in /v1 for most).</small></div>
          <div class="set-field"><label for="provLabel">Label</label><input id="provLabel" placeholder="Together AI"><small>Shown on this screen.</small></div>
          <div class="set-field set-actions"><button class="btn btn-primary" type="submit">Add provider</button></div>
        </form></details>`;
    $('setBody').querySelectorAll('form[data-addkey]').forEach((f) => f.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const input = f.querySelector('input[type=password]');
      const value = input.value.trim();
      input.value = '';                               // the key leaves the page now; it is never shown again
      if (!value) return;
      try {
        const k = await api('POST', `/api/providers/${encodeURIComponent(f.dataset.addkey)}/keys`, { value });
        toast(`Key saved as ${esc(k.env)} (…${esc(k.last4)})`, 'ok');
      } catch (e) { toast('Key not saved: ' + esc(e.message), 'bad'); }
      renderProviders();
    }));
    $('setBody').querySelectorAll('[data-show]').forEach((b) => b.addEventListener('click', () => {
      const i = $(b.dataset.show);
      i.type = i.type === 'password' ? 'text' : 'password';
      b.textContent = i.type === 'password' ? 'Show' : 'Hide';
    }));
    $('setBody').querySelectorAll('[data-test]').forEach((b) => b.addEventListener('click', async () => {
      b.disabled = true; b.textContent = 'Testing…';
      try {
        const t = await api('POST', `/api/keys/${encodeURIComponent(b.dataset.test)}/test`);
        toast(t.ok ? `Key works: ${esc(t.detail)}` : `Key failed: ${esc(t.detail)}`, t.ok ? 'ok' : 'bad');
      } catch (e) { toast('Test failed: ' + esc(e.message), 'bad'); }
      b.disabled = false; b.textContent = 'Test';
    }));
    $('setBody').querySelectorAll('[data-delkey]').forEach((b) => b.addEventListener('click', async () => {
      if (!confirm(`Delete ${b.dataset.delkey} from .env? Runs started after this will not use it.`)) return;
      try { await api('DELETE', `/api/keys/${encodeURIComponent(b.dataset.delkey)}`); toast('Key deleted', 'ok'); }
      catch (e) { toast('Not deleted: ' + esc(e.message), 'bad'); }
      renderProviders();
    }));
    $('setBody').querySelectorAll('[data-delprov]').forEach((b) => b.addEventListener('click', async () => {
      if (!confirm(`Remove provider ${b.dataset.delprov}? Its keys are deleted from .env and its models leave the chains.`)) return;
      try { await api('DELETE', `/api/providers/${encodeURIComponent(b.dataset.delprov)}`); toast('Provider removed', 'ok'); }
      catch (e) { toast('Not removed: ' + esc(e.message), 'bad'); }
      renderProviders();
    }));
    $('provForm').addEventListener('submit', async (ev) => {
      ev.preventDefault();
      try {
        await api('POST', '/api/providers', { name: $('provName').value.trim(), base_url: $('provUrl').value.trim(), label: $('provLabel').value.trim() });
        toast('Provider added: now add its key', 'ok');
      } catch (e) { toast('Not added: ' + esc(e.message), 'bad'); }
      renderProviders();
    });
  }

  function providerCard(p) {
    const id = 'key_' + p.name;
    const keys = p.keys.length ? `<table class="set-table"><thead><tr><th>Key</th><th>Stored as</th><th>Status</th><th></th></tr></thead><tbody>${p.keys.map((k, i) => `
      <tr><td>${i === 0 ? 'Main key' : 'Extra key ' + (i + 1)}</td><td><code>${esc(k.env)}</code></td>
        <td>${k.set ? `<span class="set-badge ok">set …${esc(k.last4)}</span>` : '<span class="set-badge">not set</span>'}</td>
        <td class="set-row-actions">${k.set ? `<button type="button" class="btn btn-ghost btn-sm" data-test="${esc(k.env)}">Test</button>` : ''}
          ${k.set ? `<button type="button" class="btn btn-ghost btn-sm set-danger" data-delkey="${esc(k.env)}">Delete</button>` : ''}</td></tr>`).join('')}</tbody></table>`
      : '<p class="set-muted">No key yet.</p>';
    return `<div class="set-card">
      <div class="set-card-head"><div><h3>${esc(p.label)}</h3><small class="set-muted"><code>${esc(p.name)}</code> · ${esc(p.base_url)}${p.builtin ? '' : ' · added on this machine'}</small></div>
        ${p.builtin ? '' : `<button type="button" class="btn btn-ghost btn-sm set-danger" data-delprov="${esc(p.name)}">Remove</button>`}</div>
      ${keys}
      <form class="set-keyform" data-addkey="${esc(p.name)}" autocomplete="off">
        <label for="${id}" class="set-sr">New key for ${esc(p.label)}</label>
        <input id="${id}" type="password" placeholder="${p.keys.some((k) => k.set) ? 'Add another key' : 'Paste the API key'}" autocomplete="new-password" spellcheck="false">
        <button type="button" class="btn btn-ghost btn-sm" data-show="${id}">Show</button>
        <button type="submit" class="btn btn-primary btn-sm">${p.keys.some((k) => k.set) ? 'Add key' : 'Save key'}</button>
      </form>
      ${p.signup ? `<small class="set-muted">Get a key: <a href="${esc(p.signup)}" target="_blank" rel="noopener noreferrer">${esc(p.signup)}</a></small>` : ''}
    </div>`;
  }

  // ---------------------------------------------------------------- git & github
  async function renderGit(me) {
    const d = await getJSON('/api/git');
    if (stale(me)) return;
    const t = d.token;
    $('setBody').innerHTML = `
      <p class="set-lead">The factory clones the repo you give it, commits each green task and, only when a run is told to,
      pushes its branch. It uses this machine's own GitHub login, so most machines need nothing here. A token is only for
      machines without one.</p>
      ${loginCard(d)}
      <div class="set-card">
        <div class="set-card-head"><h3>Or: a GitHub token</h3>
          <div class="set-row-actions">${t.set ? `<span class="set-badge ok">set …${esc(t.last4)}</span>
            <button type="button" class="btn btn-ghost btn-sm set-danger" id="gitDel">Delete</button>` : '<span class="set-badge">not set</span>'}</div></div>
        <small class="set-muted">Optional. Stored as <code>${esc(t.env)}</code> in <code>.env</code> (git-ignored), sent only to GitHub as a
          header, shown here only by its last 4 characters. When set, it is used instead of the login above.</small>
        <form class="set-keyform" id="gitTokForm" autocomplete="off">
          <label for="gitTok" class="set-sr">GitHub token</label>
          <input id="gitTok" type="password" placeholder="${t.set ? 'Replace the token' : 'Paste a token (github_pat_… or ghp_…)'}" autocomplete="new-password" spellcheck="false">
          <button type="button" class="btn btn-ghost btn-sm" data-show="gitTok">Show</button>
          <button type="submit" class="btn btn-primary btn-sm">${t.set ? 'Replace' : 'Save token'}</button>
        </form>
        <small class="set-muted">Create one: <a href="${esc(d.token_url)}" target="_blank" rel="noopener noreferrer">fine-grained token</a>,
          only the repos the factory works on, permission <b>Contents: read and write</b> (and Metadata: read).</small>
      </div>
      <div class="set-card">
        <h3>Test access</h3>
        <form class="set-keyform" id="gitTestForm">
          <label for="gitRepo" class="set-sr">Repository</label>
          <input id="gitRepo" placeholder="owner/name or https://github.com/owner/name" spellcheck="false">
          <button type="submit" class="btn btn-primary btn-sm">Test</button>
        </form>
        <small class="set-muted">Checks which account is used (the token, else the GitHub CLI login) and whether it can read and push that repo.</small>
        <ul class="set-results" id="gitResult" aria-live="polite"></ul>
      </div>
      <div class="set-card">
        <h3>Commits</h3>
        <form class="set-grid" id="gitIdForm">
          <div class="set-field"><label for="gitName">Commit name</label><input id="gitName" maxlength="60" value="${esc(d.name)}" placeholder="${esc(d.default_name)}"><small>Every commit the factory makes uses this name. Empty: ${esc(d.default_name)}.</small></div>
          <div class="set-field"><label for="gitEmail">Commit email</label><input id="gitEmail" type="email" maxlength="100" value="${esc(d.email)}" placeholder="${esc(d.default_email)}"><small>A GitHub noreply address keeps your own email private.</small></div>
          <div class="set-field set-actions"><button class="btn btn-primary" type="submit">Save</button></div>
        </form>
      </div>
      <div class="set-card">
        <h3>Pushing</h3>
        <p class="set-muted">Runs push ${d.push_default ? '<b>by default</b>' : '<b>only when you choose it</b>'} ("Push branch at the end" on the start form),
          to the repo the run came from. Change the default under <a href="#" id="gitToRun">Run → Push by default</a>.</p>
      </div>`;
    $('setBody').querySelectorAll('[data-show]').forEach((b) => b.addEventListener('click', () => {
      const i = $(b.dataset.show);
      i.type = i.type === 'password' ? 'text' : 'password';
      b.textContent = i.type === 'password' ? 'Show' : 'Hide';
    }));
    $('gitTokForm').addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const value = $('gitTok').value.trim();
      $('gitTok').value = '';                          // the token leaves the page now; it is never shown again
      if (!value) return;
      try { const k = await api('POST', '/api/git/token', { value }); toast(`Token saved (…${esc(k.last4)})`, 'ok'); }
      catch (e) { toast('Token not saved: ' + esc(e.message), 'bad'); }
      renderGit();
    });
    if ($('gitDel')) $('gitDel').addEventListener('click', async () => {
      if (!confirm('Delete the GitHub token from .env? Git then uses this machine\'s own login.')) return;
      try { await api('DELETE', '/api/git/token'); toast('Token deleted', 'ok'); }
      catch (e) { toast('Not deleted: ' + esc(e.message), 'bad'); }
      renderGit();
    });
    $('gitTestForm').addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const b = ev.target.querySelector('button[type=submit]');
      b.disabled = true; b.textContent = 'Testing…';
      try {
        const r = await api('POST', '/api/git/test', { repo: $('gitRepo').value.trim() });
        $('gitResult').innerHTML = r.lines.map((l) => `<li>${esc(l)}</li>`).join('')
          + `<li class="${r.ok ? 'ok' : 'bad'}"><b>${r.ok ? 'Ready' : 'Not ready'}</b></li>`;
      } catch (e) { $('gitResult').innerHTML = `<li class="bad">Test failed: ${esc(e.message)}</li>`; }
      b.disabled = false; b.textContent = 'Test';
    });
    $('gitIdForm').addEventListener('submit', async (ev) => {
      ev.preventDefault();
      try { await api('PUT', '/api/git/identity', { name: $('gitName').value.trim(), email: $('gitEmail').value.trim() }); toast('Commit name saved: it applies from the next run', 'ok'); }
      catch (e) { toast('Not saved: ' + esc(e.message), 'bad'); }
      renderGit();
    });
    $('gitToRun').addEventListener('click', (ev) => { ev.preventDefault(); show('run'); });
    bindLogin(d);
  }

  function loginCard(d) {
    const gh = d.gh || {};
    const accounts = (gh.accounts || []).map((a) => `<b>${esc(a.name)}</b>${a.active ? ' (active)' : ''}`).join(', ');
    const helper = d.git_helper || 'nothing set up (git will ask)';
    const lg = d.login || {};
    const pending = lg.running && lg.code;
    return `<div class="set-card" id="ghCard">
      <div class="set-card-head"><div><h3>GitHub login on this machine</h3>
        <small class="set-muted">No token needed: the GitHub CLI keeps the login in the system keyring.</small></div>
        ${gh.active ? '<span class="set-badge ok">signed in</span>' : '<span class="set-badge">not signed in</span>'}</div>
      <table class="set-table"><tbody>
        <tr><td>GitHub CLI</td><td>${!gh.installed ? 'not installed (<a href="https://cli.github.com" target="_blank" rel="noopener noreferrer">get it</a>)'
          : accounts ? 'signed in as ' + accounts : 'installed, not signed in'}</td></tr>
        <tr><td>git uses</td><td>${esc(helper)}</td></tr>
      </tbody></table>
      ${pending ? `<div class="set-login" role="status">
          <p>Enter this code on GitHub, then approve:</p>
          <div class="set-code">${esc(lg.code)}</div>
          <div class="set-row-actions"><a class="btn btn-primary btn-sm" href="${esc(lg.url)}" target="_blank" rel="noopener noreferrer">Open github.com/login/device</a>
            <button type="button" class="btn btn-ghost btn-sm" id="ghCancel">Cancel</button></div>
          <small class="set-muted">Waiting for GitHub… this updates by itself.</small></div>`
        : gh.installed ? `<div class="set-row-actions">
          <button type="button" class="btn btn-primary btn-sm" id="ghLogin">${gh.active ? 'Sign in another account' : 'Sign in with GitHub'}</button>
          ${gh.active && d.git_helper !== 'GitHub CLI' ? '<button type="button" class="btn btn-ghost btn-sm" id="ghGit">Let git use this login</button>' : ''}</div>
          <small class="set-muted">Sign in opens a one-time code for github.com. "Let git use this login" runs <code>gh auth setup-git</code>
          (changes this machine's git settings for github.com).</small>` : ''}
    </div>`;
  }

  let loginPoll = 0;
  function bindLogin(d) {
    clearInterval(loginPoll);
    if ($('ghLogin')) $('ghLogin').addEventListener('click', async (ev) => {
      ev.target.disabled = true; ev.target.textContent = 'Starting…';
      try { const r = await api('POST', '/api/git/login'); window.open(r.url, '_blank', 'noopener'); }
      catch (e) { toast('Sign-in did not start: ' + esc(e.message), 'bad'); }
      renderGit();
    });
    if ($('ghCancel')) $('ghCancel').addEventListener('click', async () => { await api('DELETE', '/api/git/login').catch(() => {}); renderGit(); });
    if ($('ghGit')) $('ghGit').addEventListener('click', async () => {
      if (!confirm('Set git on this machine to use the GitHub CLI login for github.com (gh auth setup-git)?')) return;
      try { const r = await api('POST', '/api/git/use-gh'); toast('git now uses: ' + esc(r.git_helper || 'GitHub CLI'), 'ok'); }
      catch (e) { toast('Not changed: ' + esc(e.message), 'bad'); }
      renderGit();
    });
    if ((d.login || {}).running) {
      loginPoll = setInterval(async () => {
        if (current !== 'git' || !$('ghCard')) { clearInterval(loginPoll); return; }
        const st = await getJSON('/api/git/login').catch(() => ({}));
        if (!st.running) {
          clearInterval(loginPoll);
          toast(st.done ? 'Signed in to GitHub' : 'Sign-in did not finish (cancelled or the code expired)', st.done ? 'ok' : 'bad');
          renderGit();
        }
      }, 3000);
    }
  }

  // ---------------------------------------------------------------- models & chains
  async function renderChains(me) {
    const d = await getJSON('/api/providers');
    if (stale(me)) return;
    const models = d.models;                              // every "provider:model" the factory knows
    $('setBody').innerHTML = `
      <p class="set-lead">A chain is tried top to bottom; the next model is used when one is busy, too small for the prompt,
      or failing. Planner, test writer and reviewer use their chains through the gateway, the builder (Aider) uses <b>coder</b>.
      Extra keys of a provider are added after each of its models automatically.</p>
      ${Object.entries(d.chains).map(([name, entries]) => `
        <div class="set-card" data-chain="${esc(name)}"><div class="set-card-head"><h3>${esc(name)}</h3>
          ${d.chain_changed[name] ? `<button type="button" class="linkbtn" data-resetchain="${esc(name)}">Reset to the files</button>` : ''}</div>
          <ol class="set-chain">${entries.map((e, i) => `<li><code>${esc(e)}</code>${d.limits[e] ? `<small class="set-muted">${esc(fmtLimits(d.limits[e]))}</small>` : ''}
            <span class="set-row-actions"><button type="button" class="btn btn-ghost btn-sm" data-move="-1" data-i="${i}" ${i === 0 ? 'disabled' : ''} aria-label="Move up">↑</button>
            <button type="button" class="btn btn-ghost btn-sm" data-move="1" data-i="${i}" ${i === entries.length - 1 ? 'disabled' : ''} aria-label="Move down">↓</button>
            <button type="button" class="btn btn-ghost btn-sm set-danger" data-drop="${i}" ${entries.length === 1 ? 'disabled' : ''} aria-label="Remove">✕</button></span></li>`).join('')}</ol>
          <div class="set-keyform"><label class="set-sr" for="add_${esc(name)}">Add a model to ${esc(name)}</label>
            <select id="add_${esc(name)}">${models.filter((m) => !entries.includes(m)).map((m) => `<option>${esc(m)}</option>`).join('')}</select>
            <button type="button" class="btn btn-ghost btn-sm" data-add="${esc(name)}">Add to chain</button></div>
        </div>`).join('')}
      <details class="set-card set-add"><summary>Add a model</summary>
        <form class="set-grid" id="modelForm">
          <div class="set-field"><label for="mProv">Provider</label><select id="mProv">${d.providers.map((p) => `<option value="${esc(p.name)}">${esc(p.label)}</option>`).join('')}</select><small>Its key is set under Providers &amp; keys.</small></div>
          <div class="set-field"><label for="mId">Model id</label><input id="mId" required placeholder="e.g. qwen/qwen3.8-27b"><small>Exactly as the provider names it.</small></div>
          <div class="set-field"><label for="mTpm">Tokens a minute</label><input id="mTpm" type="number" min="0" placeholder="8000"><small>Free-tier limit; 0 or empty = unlimited.</small></div>
          <div class="set-field"><label for="mTpd">Tokens a day</label><input id="mTpd" type="number" min="0" placeholder="200000"><small>Used by the quota estimate.</small></div>
          <div class="set-field"><label for="mChain">Add to chain</label><select id="mChain"><option value="">(none)</option>${Object.keys(d.chains).map((c) => `<option>${esc(c)}</option>`).join('')}</select><small>Appended at the end; reorder above.</small></div>
          <div class="set-field set-actions"><button class="btn btn-primary" type="submit">Add model</button></div>
        </form></details>
      <p class="set-note">Saved to <code>config/local.yaml</code> on this machine (git-ignored). Run <code>python factory.py models</code> to check every entry answers.</p>`;
    const saveChain = async (name, entries) => {
      try { await api('PUT', '/api/chains', { name, entries }); } catch (e) { toast('Not saved: ' + esc(e.message), 'bad'); }
      renderChains();
    };
    $('setBody').querySelectorAll('[data-chain]').forEach((card) => {
      const name = card.dataset.chain;
      const entries = d.chains[name].slice();
      card.querySelectorAll('[data-move]').forEach((b) => b.addEventListener('click', () => {
        const i = Number(b.dataset.i), j = i + Number(b.dataset.move);
        [entries[i], entries[j]] = [entries[j], entries[i]];
        saveChain(name, entries);
      }));
      card.querySelectorAll('[data-drop]').forEach((b) => b.addEventListener('click', () => {
        entries.splice(Number(b.dataset.drop), 1);
        saveChain(name, entries);
      }));
      const add = card.querySelector('[data-add]');
      if (add) add.addEventListener('click', () => {
        const v = card.querySelector('select').value;
        if (v) saveChain(name, entries.concat([v]));
      });
      const reset = card.querySelector('[data-resetchain]');
      if (reset) reset.addEventListener('click', async () => {
        try { await api('DELETE', '/api/chains/' + encodeURIComponent(name)); } catch (e) { toast(esc(e.message), 'bad'); }
        renderChains();
      });
    });
    $('modelForm').addEventListener('submit', async (ev) => {
      ev.preventDefault();
      try {
        await api('POST', '/api/models', { provider: $('mProv').value, model: $('mId').value.trim(),
          tpm: Number($('mTpm').value) || 0, tpd: Number($('mTpd').value) || 0, chain: $('mChain').value });
        toast('Model added', 'ok');
      } catch (e) { toast('Not added: ' + esc(e.message), 'bad'); }
      renderChains();
    });
  }

  const fmtLimits = (l) => [l.tpm ? `${Math.round(l.tpm / 1000)}K/min` : '', l.itpm ? `${Math.round(l.itpm / 1000)}K in/min` : '',
    l.tpd ? `${Math.round(l.tpd / 1000)}K/day` : ''].filter(Boolean).join(' · ');
})();
