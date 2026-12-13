// Factory UI for plain HTML/JS (MIT). The look is all in factory-ui.css; this file only adds behaviour that CSS
// cannot: tabs, dialogs, theme toggle. Load it with <script type="module" src="./ui/ui.js"></script>.
//
// Markup examples (copy these):
//   <main class="ui-page">
//     <header class="ui-page-header"><div><h1>Orders</h1><p class="ui-subtitle">All orders this week</p></div>
//       <button class="ui-btn ui-btn-primary" data-ui-open="new-order">New order</button></header>
//     <section class="ui-section"><h2 class="ui-section-title">Recent</h2>
//       <div class="ui-table-wrap"><table class="ui-table">...</table></div></section>
//   </main>
//   <dialog class="ui-dialog" id="new-order" aria-label="New order"><form class="ui-dialog-body" method="dialog">
//     <h2>New order</h2><div class="ui-field"><label for="o-name">Name</label><input id="o-name" class="ui-input"></div>
//     <div class="ui-form-actions"><button class="ui-btn" value="cancel">Cancel</button>
//       <button class="ui-btn ui-btn-primary" value="ok">Save</button></div></form></dialog>
//   <div class="ui-tabs" role="tablist" aria-label="Views"><button class="ui-tab" role="tab" aria-selected="true"
//     data-ui-tab="list">List</button><button class="ui-tab" role="tab" data-ui-tab="board">Board</button></div>
//   <div data-ui-panel="list">...</div><div data-ui-panel="board" hidden>...</div>

export function openDialog(id) {
  const d = document.getElementById(id);
  if (!d) return;
  if (typeof d.showModal === "function") d.showModal(); else d.setAttribute("open", "");
}

export function closeDialog(id) {
  const d = document.getElementById(id);
  if (!d) return;
  if (typeof d.close === "function") d.close(); else d.removeAttribute("open");
}

export function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  try { localStorage.setItem("ui-theme", theme); } catch { /* private mode */ }
}

export function initUi(root = document) {
  root.querySelectorAll("[data-ui-open]").forEach(b =>
    b.addEventListener("click", () => openDialog(b.getAttribute("data-ui-open"))));
  root.querySelectorAll("[data-ui-close]").forEach(b =>
    b.addEventListener("click", () => closeDialog(b.getAttribute("data-ui-close"))));
  root.querySelectorAll(".ui-tabs").forEach(list => {
    const tabs = [...list.querySelectorAll("[data-ui-tab]")];
    const show = tab => tabs.forEach(t => {
      const on = t === tab;
      t.setAttribute("aria-selected", String(on));
      const panel = root.querySelector(`[data-ui-panel="${t.getAttribute("data-ui-tab")}"]`);
      if (panel) panel.hidden = !on;
    });
    tabs.forEach(t => t.addEventListener("click", () => show(t)));
  });
  try { const saved = localStorage.getItem("ui-theme"); if (saved) document.documentElement.dataset.theme = saved; } catch { /* */ }
}

if (typeof document !== "undefined") {
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => initUi());
  else initUi();
}
