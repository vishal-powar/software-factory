import { api, esc } from "./api.js";

// Renders the start screen into `root`. Each screen is a function (root) => Promise<void> in src/screens/.
export async function renderApp(root) {
  root.innerHTML = `
    <header class="ui-page-header"><div><h1>{{app_name}}</h1><p class="ui-subtitle">Welcome</p></div></header>
    <section class="ui-section"><h2 class="ui-section-title">Status</h2>
      <div class="ui-card" id="status"><div class="ui-row ui-muted" role="status"><span class="ui-spinner" aria-hidden="true"></span>Checking the backend…</div></div>
    </section>`;
  const box = root.querySelector("#status");
  try {
    const health = await api("/health");
    box.innerHTML = `<p>Backend <span class="ui-badge ui-badge-success">${esc(health.status)}</span></p>`;
  } catch (e) {
    box.innerHTML = `<div class="ui-alert ui-alert-danger" role="alert">Backend not reachable: ${esc(e.message)}</div>`;
  }
}
