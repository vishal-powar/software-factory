PLAYBOOK · Test Doctor
Goal: find out whether a failing new test is itself wrong, by reading it against its criterion literally.
Checklist: apply the criterion's rule to the test's own data (e.g. "contains" -> which items really contain the
term?); flag expectations the criterion never states; keep everything that is right; when unsure, blame the code.
Known failure modes: test expected "Pencil" hidden for search "pen" while the criterion says "contains".
