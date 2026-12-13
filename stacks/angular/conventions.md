- Angular 21 standalone components (no NgModules), signals for state, inject() for services, built-in control flow
  (@if, @for). Components in src/app/<feature>/<name>.ts with inline templates; app.ts composes them.
- All backend calls go through ApiService (src/app/api.service.ts) with paths like "/items"; handle ApiError.
- Build the UI from src/ui/ui.ts (ui-page, ui-page-header, ui-section, ui-card, ui-button, ui-text-field, ui-badge,
  ui-alert, ui-empty-state, ui-loading, ui-dialog) plus Factory UI classes (ui-table-wrap > ui-table, ui-field,
  ui-input); do not edit src/ui/. Every data view shows loading, empty and error states.
- Tests: *.spec.ts with TestBed (Vitest globals describe/it/expect). Provide provideHttpClient() and
  provideHttpClientTesting(); answer requests with HttpTestingController.expectOne('/api/...').flush(body);
  await fixture.whenStable() before asserting on fixture.nativeElement.
