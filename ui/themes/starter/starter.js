// Starter theme: every number comes from the factory's API (see ui/README.md for the endpoint list).
const $ = (id) => document.getElementById(id);
const post = (url, body) => fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body || {}) }).then((r) => r.json());

async function refresh() {
  const st = await fetch('/api/status').then((r) => r.json());
  $('status').textContent = st.text;
  $('run').textContent = st.run || 'no run';
  $('pdf').href = st.run ? `/report?run=${st.run}&print=1` : '#';
  const s = await fetch('/api/state').then((r) => r.json());
  $('tasks').innerHTML = (s.tasks || []).map((t) => `<li class="${t.status}">${t.title} · ${t.status}</li>`).join('');
}
$('go').onclick = async () => {
  const problem = prompt('Problem statement'); if (!problem) return;
  const repo = prompt('Repo folder or git URL (empty for a new app)') || '';
  const r = await post('/api/start', { problem, repo, options: {} }); alert(r.ok ? `Run ${r.run} started` : r.error);
};
$('change').onclick = async () => {
  const text = prompt('Change request'); if (!text) return;
  const r = await post('/api/change', { text }); alert(r.ok ? r.note : r.error);
};
$('app').onclick = async () => {
  const r = await post('/api/app/start');
  const url = (r.parts || []).find((p) => p.ok)?.url;
  if (url) window.open(url, '_blank'); else alert(r.error || 'The app did not start');
};
refresh();
setInterval(refresh, 3000);
