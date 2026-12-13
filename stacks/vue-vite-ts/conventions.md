- Vue 3 single-file components with <script setup lang="ts">, TypeScript strict. Components in
  src/components/<Name>.vue; screens in src/pages/<Name>Page.vue; App.vue composes them. Keep App.vue small.
- All backend calls go through api() in src/api.ts with paths like "/items" (it adds /api); handle ApiError.
- Build the UI from src/ui/ui.ts (UiPage, UiPageHeader, UiSection, UiCard, UiButton, UiTextField, UiSelectField,
  UiTable, UiBadge, UiAlert, UiEmptyState, UiLoading, UiTabs, UiDialog); do not edit src/ui/. Use v-model on fields.
  Every data view shows loading, empty and error states.
- Tests: Vitest + @vue/test-utils (mount, flushPromises). Mock fetch with vi.stubGlobal("fetch", ...) returning
  new Response(JSON.stringify(body), {status}); await flushPromises() before asserting; query text, roles, labels.
