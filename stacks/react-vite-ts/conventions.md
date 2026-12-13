- React 19 function components with hooks, TypeScript strict. One component per file in src/components/<Name>.tsx;
  screens in src/pages/<Name>Page.tsx; App.tsx composes them. Keep App.tsx small.
- All backend calls go through api() in src/api.ts with paths like "/items" (it adds /api); handle ApiError.
- Build the UI with the app's UI library named in the UI card below (Factory UI components from src/ui/ui.tsx, or
  shadcn/ui from src/components/ui); never edit the library's own files. Every data view shows loading, empty and
  error states.
- Tests: Vitest + Testing Library (import { describe, it, expect, vi } from "vitest"). Mock fetch with
  vi.stubGlobal("fetch", ...) returning new Response(JSON.stringify(body), {status}); call cleanup() after each test.
  Query by role/label/text; jest-dom matchers are not installed (use toBeTruthy, textContent, .checked).
