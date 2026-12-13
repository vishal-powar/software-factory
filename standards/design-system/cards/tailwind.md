Tailwind CSS (this app styles with utility classes):
- Use Tailwind utilities in markup; no new CSS files, no inline style attributes, no arbitrary hex values (bg-[#..]).
- Keep a consistent scale: spacing p-4/gap-4/space-y-4, radius rounded-lg, text-sm for tables and forms, text-2xl for h1.
- Reuse the app's existing component classes and colours (tailwind.config / @theme); if Factory UI tokens are present,
  prefer bg-surface, text-muted, bg-primary, border-border.
- Layout: max-w-6xl mx-auto px-4 page; grid gap-4 sm:grid-cols-2 lg:grid-cols-3; flex items-center gap-2 rows.
- States: hover:, focus-visible:ring-2, disabled:opacity-50; dark: variants when the app supports dark mode.
