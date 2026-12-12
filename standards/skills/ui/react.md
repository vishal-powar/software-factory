React:
- Function components and hooks; follow the existing file layout (components/, api.js, ...).
- Controlled inputs (value + onChange); derive filtered/sorted lists from state while rendering, do not copy them into more state.
- Data fetching stays in the existing api module; components get data through props or one hook.
- Stable keys from ids, never array indexes for editable lists.
- Small components: one job each; lift state to the nearest common parent.
- Tests: @testing-library/react render + screen queries; user events with fireEvent/userEvent; clean up between tests.
