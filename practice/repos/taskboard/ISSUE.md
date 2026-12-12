# Story to open as a GitHub issue during the run

Open this on your practice repo about 15–20 minutes after the run starts, so the factory picks it up mid-run.

**Title:** Task priority and sorting

**Body:**

> As a project member I want to give tasks a priority so the important ones come first.
>
> - Priority is one of `low`, `normal` (default), `high`.
> - It can be chosen when a task is created and changed later (`PATCH /tasks/:id` accepts `priority`).
> - The task list is sorted by priority (high first), then by due date (earliest first, tasks without a date
>   last), then newest first.
> - High-priority tasks show a "High" label.
> - An unknown priority answers 400 `{code: "validation_error"}`.
