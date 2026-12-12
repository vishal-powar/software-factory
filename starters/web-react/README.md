# Web app starter (React + Vite + Vitest)

A blank starting point for a frontend built from scratch by the Software Factory.

- `npm install`, `npm test` (Vitest + Testing Library, jsdom), `npm run dev` (http://localhost:5173), `npm run build`.
- Components in `src/components/`, one test file next to each (`Name.test.jsx`); plain CSS in `src/styles.css`.
- Tests use `@testing-library/react` with plain assertions (`toBeTruthy`, `toBeNull`, `.textContent`);
  `@testing-library/jest-dom` is not installed. `@testing-library/user-event` is available for clicks and typing.
