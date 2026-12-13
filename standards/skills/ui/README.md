# UI skills for the builder and test writer

Short cards added to a frontend task's rules card (`core/repo.py: ui_skills`). Kept small on purpose: every
character is sent with every builder call (token rule T3).

| File | Given to | When |
|---|---|---|
| `quality.md` | every frontend task | always |
| `react.md`, `angular.md`, `vue.md` | frontend tasks of that framework | detected from package.json |
| `patterns/<name>.md` | a task whose text mentions the pattern | keywords in `patterns/index.yaml` |
| styling card (`standards/design-system/cards`) | every frontend task | Factory UI when installed, else the app's CSS framework or component library (`core/ui_libs.style_card`) |
| a UI library's own agent docs | existing apps whose library ships `llms.txt` / `agents/` | `core/ui_libs.docs` |

Add a card: write a markdown file of at most ~700 characters, then (for a pattern) add its keywords to
`patterns/index.yaml`.
