// Factory UI for Angular (standalone components, Angular 16+; MIT). Thin wrappers over factory-ui.css.
// Add the stylesheet once: "styles": ["src/ui/factory-ui.css", ...] in angular.json (or @import it in styles.css).
// Use:  imports: [UiPage, UiPageHeader, UiCard, UiButton, ...] in a standalone component.
// Plain classes work too (<button class="ui-btn ui-btn-primary">): these components only save typing and wire aria.
import { Component, ElementRef, EventEmitter, Input, OnChanges, Output, ViewChild } from "@angular/core";

let uid = 0;

@Component({ selector: "ui-page", standalone: true, template: `<main class="ui-page"><ng-content /></main>` })
export class UiPage {}

@Component({
  selector: "ui-page-header", standalone: true,
  template: `<header class="ui-page-header">
    <div><h1>{{ title }}</h1>@if (subtitle) {<p class="ui-subtitle">{{ subtitle }}</p>}</div>
    <div class="ui-row ui-gap-2"><ng-content select="[actions]" /></div></header>`,
})
export class UiPageHeader { @Input({ required: true }) title = ""; @Input() subtitle?: string; }

@Component({
  selector: "ui-section", standalone: true,
  template: `<section class="ui-section">
    @if (title) {<div class="ui-row ui-between"><h2 class="ui-section-title">{{ title }}</h2><ng-content select="[actions]" /></div>}
    <ng-content /></section>`,
})
export class UiSection { @Input() title?: string; }

@Component({ selector: "ui-stack", standalone: true, template: `<div class="ui-stack"><ng-content /></div>` })
export class UiStack {}

@Component({ selector: "ui-grid", standalone: true, template: `<div [class]="cols ? 'ui-grid-' + cols : 'ui-grid'"><ng-content /></div>` })
export class UiGrid { @Input() cols?: 2 | 3 | 4; }

@Component({
  selector: "ui-card", standalone: true,
  template: `<div class="ui-card" [class.ui-flush]="flush">
    @if (title) {<div class="ui-card-header"><h3 class="ui-card-title">{{ title }}</h3><ng-content select="[actions]" /></div>}
    <ng-content /></div>`,
})
export class UiCard { @Input() title?: string; @Input() flush = false; }

@Component({
  selector: "ui-button", standalone: true,
  template: `<button [type]="type" [disabled]="disabled" class="ui-btn" [class.ui-btn-primary]="variant === 'primary'"
    [class.ui-btn-danger]="variant === 'danger'" [class.ui-btn-ghost]="variant === 'ghost'" [class.ui-btn-sm]="size === 'sm'"
    [attr.aria-label]="ariaLabel" (click)="pressed.emit($event)"><ng-content /></button>`,
})
export class UiButton {
  @Input() variant?: "primary" | "danger" | "ghost"; @Input() size?: "sm"; @Input() disabled = false;
  @Input() type: "button" | "submit" | "reset" = "button"; @Input() ariaLabel?: string;
  @Output() pressed = new EventEmitter<MouseEvent>();
}

@Component({
  selector: "ui-text-field", standalone: true,
  template: `<div class="ui-field"><label [for]="id">{{ label }}</label>
    <input [id]="id" class="ui-input" [type]="type" [value]="value" [attr.aria-invalid]="error ? 'true' : null"
      (input)="valueChange.emit($any($event.target).value)" />
    @if (error) {<span class="ui-error-text" role="alert">{{ error }}</span>} @else if (hint) {<span class="ui-hint">{{ hint }}</span>}</div>`,
})
export class UiTextField {
  @Input({ required: true }) label = ""; @Input() value: string | number = ""; @Input() type = "text";
  @Input() hint?: string; @Input() error?: string; @Output() valueChange = new EventEmitter<string>();
  id = `ui-${++uid}`;
}

@Component({
  selector: "ui-badge", standalone: true,
  template: `<span class="ui-badge" [class]="tone ? 'ui-badge ui-badge-' + tone : 'ui-badge'"><ng-content /></span>`,
})
export class UiBadge { @Input() tone?: "success" | "warning" | "danger" | "info" | "primary"; }

@Component({
  selector: "ui-alert", standalone: true,
  template: `<div [class]="tone ? 'ui-alert ui-alert-' + tone : 'ui-alert'" [attr.role]="tone === 'danger' ? 'alert' : 'status'"><ng-content /></div>`,
})
export class UiAlert { @Input() tone?: "success" | "warning" | "danger"; }

@Component({
  selector: "ui-empty-state", standalone: true,
  template: `<div class="ui-empty"><p class="ui-empty-title">{{ title }}</p><ng-content /></div>`,
})
export class UiEmptyState { @Input({ required: true }) title = ""; }

@Component({
  selector: "ui-loading", standalone: true,
  template: `<div class="ui-row ui-muted" role="status"><span class="ui-spinner" aria-hidden="true"></span>{{ label }}</div>`,
})
export class UiLoading { @Input() label = "Loading…"; }

@Component({
  selector: "ui-dialog", standalone: true,
  template: `<dialog #dlg class="ui-dialog" [attr.aria-label]="title" (close)="closed.emit()" (cancel)="closed.emit()">
    @if (open) {<div class="ui-dialog-body"><h2>{{ title }}</h2><ng-content />
      <div class="ui-form-actions"><ng-content select="[actions]" /></div></div>}</dialog>`,
})
export class UiDialog implements OnChanges {
  @Input() open = false; @Input({ required: true }) title = ""; @Output() closed = new EventEmitter<void>();
  @ViewChild("dlg", { static: true }) dlg!: ElementRef<HTMLDialogElement>;
  ngOnChanges() {
    const d = this.dlg?.nativeElement; if (!d) return;
    if (this.open && !d.open) { if (typeof d.showModal === "function") d.showModal(); else d.setAttribute("open", ""); }
    if (!this.open && d.open) { if (typeof d.close === "function") d.close(); else d.removeAttribute("open"); }
  }
}

export const UI = [UiPage, UiPageHeader, UiSection, UiStack, UiGrid, UiCard, UiButton, UiTextField, UiBadge, UiAlert,
  UiEmptyState, UiLoading, UiDialog] as const;
