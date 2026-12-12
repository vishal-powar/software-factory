Bot the Builders - control screen UI (reference)
================================================

Plain HTML + CSS + JavaScript. No build step and no libraries.

  dashboard.html   page structure: header, Live / Insights / Trail views, details drawer, start dialog
  dashboard.css    dark theme with the factory palette and the one-screen layout
  dashboard.js     rendering, charts, drawer, keyboard shortcuts (1/2/3), polling every few seconds

The page loads its CSS and JS from /static/, and reads live data from a small JSON API:
  GET  /api/state, /api/events, /api/metrics, /api/task/{id}, /api/runs, /api/config
  POST /api/start, /api/stop, /api/restart, /api/answer

Opened on its own (double-click), it shows the layout but no data. To see it working, serve these
three files from a backend that answers the endpoints above, or adapt the fetch calls in dashboard.js
to your own API.
