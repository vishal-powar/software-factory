# Problem: due dates and an overdue view

Paste this as the factory's problem statement (existing-repo mode, repo = your copy of this codebase).

> Add due dates to tasks in Taskboard.
>
> - A task can have an optional due date (a calendar date, no time). It can be set when the task is created
>   and changed or cleared later.
> - The task list shows each task's due date. A task that is not done and whose due date is before today is
>   marked "Overdue".
> - The task list has a filter: All / Open / Overdue. The choice is kept in the URL (`?filter=overdue`) so the
>   page can be reloaded or shared.
> - The API: `POST /projects/:id/tasks` accepts `dueDate` (YYYY-MM-DD); `PATCH /tasks/:id` accepts `dueDate`
>   (or `null` to clear) next to `done`; `GET /projects/:id/tasks?status=overdue|open` filters on the server.
>   A bad date answers 400 with `{code: "validation_error"}`.
> - Sample data gets at least one overdue task and one task due in the future.
> - Keep the existing tests passing; add API tests (against the database) and UI tests for the new behaviour.

Deliberately unclear (the judges score how this is handled; the factory should ask or decide and write it down):
- Whose "today": the server's time zone or the user's?
- Is a task due today overdue? (Expected reading: no, only before today.)
- Does "Open" include overdue tasks? (Expected reading: yes.)
