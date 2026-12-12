# UI skills for the builder and test writer

Short cards added to a frontend task's rules card (`core/repo.py: ui_skills`). Kept small on purpose: every
character is sent with every builder call (token rule T3).

| File | Given to | When |
|---|---|---|
| `quality.md` | every frontend task | always |
| `react.md`, `angular.md`, `vue.md` | frontend tasks of that framework | detected from package.json |
| `patterns/<name>.md` | a task whose text mentions the pattern | keywords in `patterns/index.yaml` |
| Sunset rules + component docs | projects that depend on `…/sunset-ui` | detected (see standards/skills/sunset-ui.md) |

Add a card: write a markdown file of at most ~700 characters, then (for a pattern) add its keywords to
`patterns/index.yaml`.
