shadcn/ui + Tailwind (React): components live in src/components/ui (Button, Card, Input, Label, Table, Badge, Dialog,
Tabs, Select, Alert, Skeleton). Rules:
- Import from "@/components/ui/<name>" (or the app's alias); never edit those files, compose them in your own components.
- Use variants (variant="destructive|outline|ghost|secondary", size="sm|icon") instead of custom classes.
- Spacing and layout with Tailwind utilities (flex, grid, gap-4, max-w-6xl mx-auto p-6); colours via theme tokens
  (bg-background, text-muted-foreground, bg-primary, border); no hex values.
- Every input pairs with <Label htmlFor>; dialogs use Dialog/DialogContent/DialogTitle.
- If a component the task needs is not in src/components/ui, build it from the existing ones; do not add packages.
