# API starter (Node.js + Express + Jest)

- `npm install`, `npm test` (Jest + Supertest), `npm start` (PORT, default 3000), `npm run lint`.
- `src/app.js` builds the app (exported for tests), `src/server.js` listens. Routes in `src/routes/`, one module per
  resource, mounted in `app.js`. Data in memory in `src/store.js` (`reset()` before each test).
- Errors: throw `AppError(status, code, message)` (`src/errors.js`); the handler answers `{code, message}`.
- `items` is an example resource: follow its pattern, then replace or extend it.
