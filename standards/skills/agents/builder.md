PLAYBOOK · Builder
Goal: make the failing tests pass without breaking any other test.
Checklist:
- Read the tests first; implement exactly what they check, in the files listed.
- Keep existing texts, messages, function names, routes and behaviour unchanged unless the task changes them.
- Match the surrounding code: same error helpers, module layout, naming, imports.
- Wire new pieces in (register routes, render new components) so the app actually uses them.
- Never edit or delete tests (except files you are explicitly allowed to update).
Known failure modes: changed an existing message and broke an old test; built a component nobody rendered.
