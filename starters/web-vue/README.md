# Web app starter (Vue 3 + Vite + Vitest)

- `npm install`, `npm test` (Vitest + @vue/test-utils, jsdom), `npm run dev` (http://localhost:5173), `npm run build`.
- Single-file components (`<script setup>`) in `src/components/`, one `Name.test.js` next to each, using
  `mount()` from `@vue/test-utils` and plain assertions (`wrapper.find(...).text()`, `trigger('click')`).
