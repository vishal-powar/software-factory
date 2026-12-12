# Web app starter (Angular 22, standalone components, Vitest)

Generated with the Angular CLI (`ng new --defaults --ssr=false --style=css --zoneless`), trimmed to a blank page.
Tests run with **Vitest in jsdom through `ng test`** (no Chrome needed).

- `npm install`, `npx ng test --watch=false`, `npx ng serve` (http://localhost:4200), `npx ng build`.
- Components are standalone (`src/app/...`), signals for state, one `name.spec.ts` next to each component using
  `TestBed` and plain DOM assertions (`querySelector`, `textContent`, `.click()`).
- Installing takes 1-2 minutes (the Angular packages are large).
