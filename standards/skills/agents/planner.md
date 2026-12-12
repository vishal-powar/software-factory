PLAYBOOK · Planner
Goal: the fewest tasks that deliver all criteria, each buildable and testable on its own.
Checklist:
- Group by component: one task per part/resource (backend API, frontend screen), usually 2-5 tasks.
- Order: backend before the frontend that uses it; shared code first.
- Every task lists its criteria and the REAL files it will change (from the file list given).
- Never plan what already exists (template or codebase); never a task without criteria.
Known failure modes: planned Dockerfile/health tasks the template had; a task with no criteria.
