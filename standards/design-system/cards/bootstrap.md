Bootstrap 5 (this app uses Bootstrap classes):
- Build with Bootstrap components and utilities: container, row/col-*, card, btn btn-primary|outline-secondary|danger,
  form-label + form-control/form-select, table table-hover, badge text-bg-*, alert alert-*, nav nav-tabs, modal.
- Spacing and layout with utilities (mb-3, gap-2, d-flex, align-items-center, justify-content-between); no inline styles.
- No custom colours: use theme colours (primary, secondary, success, danger, warning, info) or the app's variables.
- Forms: every control has a form-label; validation with is-invalid + invalid-feedback.
- Do not add Bootstrap's JS unless the app already loads it; modals/tabs follow the app's existing approach.
