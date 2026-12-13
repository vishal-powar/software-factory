# Factory UI: the factory's own design system

Open source (MIT, part of the Software Factory), plain CSS, no dependency. It gives every new frontend the factory
builds a finished look from the first screen, in any framework.

| Path | What |
|---|---|
| `factory-ui.css` | tokens (colour, type, spacing, radius, shadow; light and dark), base, layout, components, utilities. Every class starts with `ui-`, so it never clashes with Tailwind, Bootstrap or the app's own CSS. |
| `react/ui.tsx` | React components: Page, PageHeader, Section, Stack, Row, Grid, Card, Stat, Button, TextField, SelectField, TextArea, Checkbox, Badge, Alert, EmptyState, Loading, Table, Tabs, Dialog |
| `vue/ui.ts` | the same for Vue 3 (render functions, no SFC compiler needed): UiPage, UiPageHeader, ... |
| `angular/ui.ts` | the same as Angular standalone components (`ui-page`, `ui-card`, ...) |
| `vanilla/ui.js` | plain HTML: tabs, dialogs, theme toggle (the look is all CSS); markup examples at the top |
| `tailwind/` | the tokens as a Tailwind 3 preset and a Tailwind 4 `@theme` file |
| `bootstrap/factory-bootstrap.css` | Bootstrap 5.3 variables mapped onto the tokens |
| `cards/*.md` | short rules cards for the builder: `factory.md`, and one per library (Tailwind, Bootstrap, shadcn/ui, Bulma, Pico.css, any component library) |

## How the factory uses it (`core/ui_libs.py`)

- **New app:** the library chosen for the run (`quality.ui_library`: `factory` (default), `tailwind`, `bootstrap`,
  or `shadcn` for React) is copied into the app at scaffold time by code, never written by a model. The Factory UI
  stylesheet and wrappers go to `src/ui/`; with Tailwind or Bootstrap the bridge files go next to them. If a choice
  cannot be set up, the run logs it and falls back to `factory`. It is fixed for the whole run.
- **Every frontend task** gets the matching card (`style_card`): the Factory UI card when `src/ui/factory-ui.css`
  is there, else the card of the CSS framework or component library the app already uses.
- **Existing app:** its own look always wins: nothing is installed, only the card of what it already uses (and
  the library's own agent docs if it ships them).

Keep cards under ~800 characters: they go with every builder call.
