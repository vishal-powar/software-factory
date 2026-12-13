- Plain JavaScript ES modules, no framework. Each screen is an exported async function render<Name>(root) in
  src/screens/<name>.js that fills `root`; src/app.js decides which screen shows. No global variables.
- All backend calls go through api() in src/api.js with paths like "/items" (it adds /api); handle ApiError.
- Markup uses Factory UI classes (ui-page-header, ui-section, ui-card, ui-btn ui-btn-primary, ui-field + label +
  ui-input, ui-table-wrap > ui-table, ui-badge-*, ui-alert, ui-empty, ui-spinner); do not edit src/ui/.
  Escape every value put into innerHTML with esc(); attach listeners after rendering. Show loading/empty/error states.
- Tests: Vitest + jsdom. Call the render function on a fresh element and assert on its DOM; mock fetch with
  vi.stubGlobal("fetch", ...) returning new Response(JSON.stringify(body), {status}).
