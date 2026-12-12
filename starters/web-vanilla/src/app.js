// The app, in plain JavaScript (no framework). renderApp(root) draws into `root` and wires the events,
// so tests can call it on a fresh element. Put larger pieces in their own modules next to this one.
export function renderApp(root) {
  root.innerHTML = '<h1>App</h1>';
  return root;
}
