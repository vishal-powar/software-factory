import { Component, OnInit, inject, signal } from '@angular/core';
import { ApiService } from './api.service';
import { UiAlert, UiBadge, UiCard, UiLoading, UiPage, UiPageHeader, UiSection } from '../ui/ui';

@Component({
  selector: 'app-root',
  imports: [UiPage, UiPageHeader, UiSection, UiCard, UiBadge, UiAlert, UiLoading],
  template: `
    <div class="ui-app">
      <header class="ui-topbar"><span class="ui-brand">{{ name }}</span></header>
      <ui-page>
        <ui-page-header [title]="name" subtitle="Welcome" />
        <ui-section title="Status">
          <ui-card>
            @if (error()) {
              <ui-alert tone="danger">Backend not reachable: {{ error() }}</ui-alert>
            } @else if (!status()) {
              <ui-loading label="Checking the backend…" />
            } @else {
              <p>Backend <ui-badge tone="success">{{ status() }}</ui-badge></p>
            }
          </ui-card>
        </ui-section>
      </ui-page>
    </div>`,
})
export class App implements OnInit {
  private api = inject(ApiService);
  readonly name = '{{app_name}}';
  status = signal<string | null>(null);
  error = signal<string | null>(null);

  ngOnInit() {
    this.api.get<{ status: string }>('/health').subscribe({
      next: h => this.status.set(h.status),
      error: (e: Error) => this.error.set(e.message),
    });
  }
}
