Angular:
- Follow the project's style (standalone components or NgModules; signals or RxJS) and its folder layout.
- HTTP only in services (HttpClient); components call services; templates use the async pipe or signals.
- Forms: reactive forms with validators; show validation messages under the field.
- Lists: @for/*ngFor with track by id; filtering as a computed/derived value.
- No direct DOM access; use bindings. Keep components small, logic in services.
- Tests: TestBed, provideHttpClientTesting/HttpTestingController for HTTP, query the rendered DOM by text/role.
