// Factory UI for React (MIT). Thin components over factory-ui.css: they only add the class names and the
// accessible wiring (labels, aria, dialog). Import the stylesheet once in the entry file:
//   import "./ui/factory-ui.css";
// Every component passes extra props through (className is appended), so nothing here blocks normal React.
import { useEffect, useId, useRef } from "react";
import type { ButtonHTMLAttributes, HTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes,
  TextareaHTMLAttributes } from "react";

const cx = (...c: Array<string | false | null | undefined>) => c.filter(Boolean).join(" ");
type Div = HTMLAttributes<HTMLDivElement>;

export function Page({ className, ...p }: Div) { return <main className={cx("ui-page", className)} {...p} />; }

export function PageHeader({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="ui-page-header">
      <div><h1>{title}</h1>{subtitle && <p className="ui-subtitle">{subtitle}</p>}</div>
      {actions && <div className="ui-row ui-gap-2">{actions}</div>}
    </header>
  );
}

export function Section({ title, actions, children, className, ...p }: Div & { title?: ReactNode; actions?: ReactNode }) {
  return (
    <section className={cx("ui-section", className)} {...p}>
      {(title || actions) && <div className="ui-row ui-between">{title && <h2 className="ui-section-title">{title}</h2>}{actions}</div>}
      {children}
    </section>
  );
}

export function Stack({ className, ...p }: Div) { return <div className={cx("ui-stack", className)} {...p} />; }
export function Row({ between, className, ...p }: Div & { between?: boolean }) {
  return <div className={cx("ui-row", between && "ui-between", className)} {...p} />;
}
export function Grid({ cols, className, ...p }: Div & { cols?: 2 | 3 | 4 }) {
  return <div className={cx(cols ? `ui-grid-${cols}` : "ui-grid", className)} {...p} />;
}

export function Card({ title, actions, flush, children, className, ...p }: Div & { title?: ReactNode; actions?: ReactNode; flush?: boolean }) {
  return (
    <div className={cx("ui-card", flush && "ui-flush", className)} {...p}>
      {(title || actions) && <div className="ui-card-header">{title && <h3 className="ui-card-title">{title}</h3>}{actions}</div>}
      {children}
    </div>
  );
}

export function Stat({ label, value }: { label: ReactNode; value: ReactNode }) {
  return <div className="ui-card ui-stat"><span className="ui-stat-label">{label}</span><span className="ui-stat-value">{value}</span></div>;
}

type BtnProps = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "danger" | "ghost"; size?: "sm" };
export function Button({ variant, size, className, type = "button", ...p }: BtnProps) {
  return <button type={type} className={cx("ui-btn", variant && `ui-btn-${variant}`, size && "ui-btn-sm", className)} {...p} />;
}

type FieldBase = { label: ReactNode; hint?: ReactNode; error?: ReactNode };
function FieldWrap({ id, label, hint, error, children }: FieldBase & { id: string; children: ReactNode }) {
  return (
    <div className="ui-field">
      <label htmlFor={id}>{label}</label>
      {children}
      {hint && !error && <span className="ui-hint" id={`${id}-hint`}>{hint}</span>}
      {error && <span className="ui-error-text" id={`${id}-error`} role="alert">{error}</span>}
    </div>
  );
}
export function TextField({ label, hint, error, id, className, ...p }: FieldBase & InputHTMLAttributes<HTMLInputElement>) {
  const auto = useId(); const fid = id ?? auto;
  return <FieldWrap id={fid} label={label} hint={hint} error={error}>
    <input id={fid} className={cx("ui-input", className)} aria-invalid={error ? true : undefined}
      aria-describedby={error ? `${fid}-error` : hint ? `${fid}-hint` : undefined} {...p} /></FieldWrap>;
}
export function SelectField({ label, hint, error, id, className, children, ...p }: FieldBase & SelectHTMLAttributes<HTMLSelectElement>) {
  const auto = useId(); const fid = id ?? auto;
  return <FieldWrap id={fid} label={label} hint={hint} error={error}>
    <select id={fid} className={cx("ui-select", className)} aria-invalid={error ? true : undefined} {...p}>{children}</select></FieldWrap>;
}
export function TextArea({ label, hint, error, id, className, ...p }: FieldBase & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  const auto = useId(); const fid = id ?? auto;
  return <FieldWrap id={fid} label={label} hint={hint} error={error}>
    <textarea id={fid} className={cx("ui-textarea", className)} aria-invalid={error ? true : undefined} {...p} /></FieldWrap>;
}
export function Checkbox({ label, className, ...p }: { label: ReactNode } & InputHTMLAttributes<HTMLInputElement>) {
  return <label className={cx("ui-check", className)}><input type="checkbox" {...p} />{label}</label>;
}

export function Badge({ tone, className, ...p }: HTMLAttributes<HTMLSpanElement> & { tone?: "success" | "warning" | "danger" | "info" | "primary" }) {
  return <span className={cx("ui-badge", tone && `ui-badge-${tone}`, className)} {...p} />;
}
export function Alert({ tone, className, ...p }: Div & { tone?: "success" | "warning" | "danger" }) {
  return <div role={tone === "danger" ? "alert" : "status"} className={cx("ui-alert", tone && `ui-alert-${tone}`, className)} {...p} />;
}
export function EmptyState({ title, children, action }: { title: ReactNode; children?: ReactNode; action?: ReactNode }) {
  return <div className="ui-empty"><p className="ui-empty-title">{title}</p>{children && <p>{children}</p>}{action}</div>;
}
export function Loading({ label = "Loading…" }: { label?: string }) {
  return <div className="ui-row ui-muted" role="status"><span className="ui-spinner" aria-hidden="true" />{label}</div>;
}

export function Table({ className, ...p }: HTMLAttributes<HTMLTableElement>) {
  return <div className="ui-table-wrap"><table className={cx("ui-table", className)} {...p} /></div>;
}

export function Tabs<T extends string>({ tabs, value, onChange, label }: { tabs: { id: T; label: ReactNode }[]; value: T; onChange: (id: T) => void; label: string }) {
  return (
    <div className="ui-tabs" role="tablist" aria-label={label}>
      {tabs.map(t => <button key={t.id} type="button" role="tab" className="ui-tab" aria-selected={t.id === value}
        onClick={() => onChange(t.id)}>{t.label}</button>)}
    </div>
  );
}

export function Dialog({ open, onClose, title, children, actions }: { open: boolean; onClose: () => void; title: ReactNode; children?: ReactNode; actions?: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current; if (!d) return;
    if (open && !d.open) { if (typeof d.showModal === "function") d.showModal(); else d.setAttribute("open", ""); }
    if (!open && d.open) { if (typeof d.close === "function") d.close(); else d.removeAttribute("open"); }
  }, [open]);
  return (
    <dialog ref={ref} className="ui-dialog" aria-label={typeof title === "string" ? title : undefined} onClose={onClose} onCancel={onClose}>
      {open && <div className="ui-dialog-body"><h2>{title}</h2>{children}{actions && <div className="ui-form-actions">{actions}</div>}</div>}
    </dialog>
  );
}
