Factory UI (this app's design system; stylesheet ui/factory-ui.css is already imported, do not edit it):
- Layout: ui-page > ui-page-header (h1 + ui-subtitle + actions) > ui-section; ui-grid / ui-grid-2|3|4, ui-stack, ui-row.
- Parts: ui-card, ui-btn (+ ui-btn-primary|danger|ghost, ui-btn-sm), ui-field + label + ui-input|ui-select|ui-textarea,
  ui-table-wrap > ui-table, ui-badge-success|warning|danger|info, ui-alert, ui-empty, ui-spinner, ui-tabs/ui-tab, ui-dialog.
- {WRAPPERS}
- Colours only via var(--ui-*) tokens; no hex values, no inline styles; spacing from the layout classes.
- One primary action per screen; destructive actions use ui-btn-danger and confirm first.
