# Sunset UI: rules for agents

Given to the Builder and Reviewer for every frontend task in a project that depends on Sunset UI (a package named
`@<scope>/sunset-ui`; below written `<pkg>`, the exact name is in the project's `package.json`). The full API
reference ships inside the package at `node_modules/<pkg>/agents/sunset-full.md` (one file per component in
`agents/components/`); the factory gives the relevant component files to the Builder.

## Install (once, by a person, not the AI)

- The package comes from a private registry (`https://npm.therixai.com`).
- Project `.npmrc` (committed): `<scope>:registry=https://npm.therixai.com/`
- Token only in the user's `~/.npmrc` (`//npm.therixai.com/:_authToken=...`), never in the project; it lasts 30 days.
- Peer deps: `react` and `react-dom` 19.2+, `recharts` 3.8+.

## Setup (in `main.tsx` / `main.jsx`)

```tsx
import "<pkg>/styles.css"
import "<pkg>/base.css"
import { SunsetProvider } from "<pkg>"
// wrap the whole app; with React Router pass navigate={(href) => navigate(href)}
<SunsetProvider theme="light">{app}</SunsetProvider>
```

## Rules the generated code must follow

1. **Never restyle Sunset components**: no `className`, `style`, `asChild` or `render` on them. For spacing,
   wrap in your own element.
2. **Layout only with Sunset layout components**: `Page`, `PageHeader`, `Section`, `Grid` + `GridItem`
   (12 columns, `span`, `spanMd`, `spanLg`), `Stack` (`direction`, `gap`, `align`, `justify`, `wrap`).
3. **No raw colours** (hex, rgb). For status use tokens with `var(...)`: `--sunset-status-success|warning|info`
   (+ `-foreground`, `-subtle`, `-subtle-foreground`), `--sunset-destructive`, `--sunset-destructive-subtle`.
   Never set `--sunset-*` variables.
4. **No other UI kits or icon sets**, and never copy Sunset source into the app.
5. **Controlled pairs**: `checked`+`onCheckedChange`, `value`+`onValueChange`, `open`+`onOpenChange`, or use `default…`.
6. **No own `<button>`, `<a>`, `<input>`, `<select>` inside a trigger** (DialogTrigger, PopoverTrigger, ...).
7. **No dialog inside a dialog**, no drawer inside a drawer.
8. Charts are built from `recharts` parts inside `ChartContainer`.

## Automatic checks

The package ships ESLint rules: `import sunset from "<pkg>/eslint"` with `...sunset.configs.recommended`. They catch
rules 1-7 (`sunset/no-seal-bypass`, `no-raw-color`, `no-arbitrary-values`, `no-token-override`,
`no-foreign-ui-imports`, `require-provider`, `controlled-pair`, `trigger-child`, `overlay-stacking`). When the
project's ESLint config enables them, the lint gate enforces Sunset without asking the AI.

## Tests

Sunset renders in jsdom (Vitest) without a provider; wrap a test in `SunsetProvider` when it opens a dialog, menu or
select. Jest needs `transformIgnorePatterns: ["/node_modules/(?!(<pkg>|@shadcn/react)/)"]`.
