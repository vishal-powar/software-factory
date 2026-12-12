# Web app starter (plain HTML, CSS, JavaScript + Vite + Vitest)

No framework: `index.html`, `src/styles.css`, and JavaScript modules in `src/`.
- `npm install`, `npm test` (Vitest, jsdom), `npm run dev` (http://localhost:5173), `npm run build`.
- `src/app.js` exports `renderApp(root)`: it draws into `root` and adds the event listeners. Tests call it on a
  fresh `document.createElement('div')` and use plain DOM: `querySelector`, `.textContent`, `.click()`,
  `dispatchEvent(new Event('input'))`.
