Pattern: search and filters
- State: the query/flags only; the shown list is derived: items.filter(...) on every render.
- Search box: <label>Search</label> + input, case-insensitive "contains" match, trims spaces, no submit button needed.
- Checkbox filters: a real checkbox with a label; default state as the criteria say.
- No match: a clear message instead of an empty table; if the app already has an empty-list message, reuse it.
- When the API supports the filter, keep the UI filter consistent with it (same rule).
