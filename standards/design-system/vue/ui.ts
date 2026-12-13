// Factory UI for Vue 3 (MIT). Thin components over factory-ui.css, written with render functions so they need no
// SFC compiler. Import the stylesheet once in main.ts:  import "./ui/factory-ui.css";
// Use:  import { UiPage, UiPageHeader, UiButton } from "./ui/ui";
import { defineComponent, h, onMounted, ref, watch } from "vue";
import type { PropType } from "vue";

let uid = 0;
const nextId = () => `ui-${++uid}`;

const box = (name: string, cls: string, tag = "div") =>
  defineComponent({ name, setup: (_, { slots, attrs }) => () => h(tag, { ...attrs, class: cls }, slots.default?.()) });

export const UiPage = box("UiPage", "ui-page", "main");
export const UiStack = box("UiStack", "ui-stack");
export const UiRow = box("UiRow", "ui-row");

export const UiGrid = defineComponent({
  name: "UiGrid", props: { cols: Number as PropType<2 | 3 | 4> },
  setup: (p, { slots }) => () => h("div", { class: p.cols ? `ui-grid-${p.cols}` : "ui-grid" }, slots.default?.()),
});

export const UiPageHeader = defineComponent({
  name: "UiPageHeader", props: { title: { type: String, required: true }, subtitle: String },
  setup: (p, { slots }) => () => h("header", { class: "ui-page-header" }, [
    h("div", [h("h1", p.title), p.subtitle ? h("p", { class: "ui-subtitle" }, p.subtitle) : null]),
    slots.actions ? h("div", { class: "ui-row ui-gap-2" }, slots.actions()) : null,
  ]),
});

export const UiSection = defineComponent({
  name: "UiSection", props: { title: String },
  setup: (p, { slots }) => () => h("section", { class: "ui-section" }, [
    p.title || slots.actions ? h("div", { class: "ui-row ui-between" },
      [p.title ? h("h2", { class: "ui-section-title" }, p.title) : null, slots.actions?.()]) : null,
    slots.default?.(),
  ]),
});

export const UiCard = defineComponent({
  name: "UiCard", props: { title: String, flush: Boolean },
  setup: (p, { slots }) => () => h("div", { class: ["ui-card", p.flush && "ui-flush"] }, [
    p.title || slots.actions ? h("div", { class: "ui-card-header" },
      [p.title ? h("h3", { class: "ui-card-title" }, p.title) : null, slots.actions?.()]) : null,
    slots.default?.(),
  ]),
});

export const UiButton = defineComponent({
  name: "UiButton",
  props: { variant: String as PropType<"primary" | "danger" | "ghost">, size: String as PropType<"sm">,
           type: { type: String as PropType<"button" | "submit" | "reset">, default: "button" } },
  setup: (p, { slots, attrs }) => () => h("button", {
    ...attrs, type: p.type, class: ["ui-btn", p.variant && `ui-btn-${p.variant}`, p.size && "ui-btn-sm"],
  }, slots.default?.()),
});

export const UiTextField = defineComponent({
  name: "UiTextField",
  props: { label: { type: String, required: true }, modelValue: [String, Number], hint: String, error: String,
           type: { type: String, default: "text" } },
  emits: ["update:modelValue"],
  setup(p, { emit, attrs }) {
    const id = nextId();
    return () => h("div", { class: "ui-field" }, [
      h("label", { for: id }, p.label),
      h("input", { ...attrs, id, type: p.type, class: "ui-input", value: p.modelValue,
        "aria-invalid": p.error ? "true" : undefined,
        onInput: (e: Event) => emit("update:modelValue", (e.target as HTMLInputElement).value) }),
      p.error ? h("span", { class: "ui-error-text", role: "alert" }, p.error)
        : p.hint ? h("span", { class: "ui-hint" }, p.hint) : null,
    ]);
  },
});

export const UiSelectField = defineComponent({
  name: "UiSelectField",
  props: { label: { type: String, required: true }, modelValue: [String, Number],
           options: { type: Array as PropType<{ value: string | number; label: string }[]>, default: () => [] } },
  emits: ["update:modelValue"],
  setup(p, { emit }) {
    const id = nextId();
    return () => h("div", { class: "ui-field" }, [
      h("label", { for: id }, p.label),
      h("select", { id, class: "ui-select", value: p.modelValue,
        onChange: (e: Event) => emit("update:modelValue", (e.target as HTMLSelectElement).value) },
        p.options.map(o => h("option", { value: o.value }, o.label))),
    ]);
  },
});

export const UiBadge = defineComponent({
  name: "UiBadge", props: { tone: String as PropType<"success" | "warning" | "danger" | "info" | "primary"> },
  setup: (p, { slots }) => () => h("span", { class: ["ui-badge", p.tone && `ui-badge-${p.tone}`] }, slots.default?.()),
});

export const UiAlert = defineComponent({
  name: "UiAlert", props: { tone: String as PropType<"success" | "warning" | "danger"> },
  setup: (p, { slots }) => () => h("div", { class: ["ui-alert", p.tone && `ui-alert-${p.tone}`],
    role: p.tone === "danger" ? "alert" : "status" }, slots.default?.()),
});

export const UiEmptyState = defineComponent({
  name: "UiEmptyState", props: { title: { type: String, required: true } },
  setup: (p, { slots }) => () => h("div", { class: "ui-empty" },
    [h("p", { class: "ui-empty-title" }, p.title), slots.default?.(), slots.action?.()]),
});

export const UiLoading = defineComponent({
  name: "UiLoading", props: { label: { type: String, default: "Loading…" } },
  setup: p => () => h("div", { class: "ui-row ui-muted", role: "status" },
    [h("span", { class: "ui-spinner", "aria-hidden": "true" }), p.label]),
});

export const UiTable = defineComponent({
  name: "UiTable",
  setup: (_, { slots }) => () => h("div", { class: "ui-table-wrap" }, [h("table", { class: "ui-table" }, slots.default?.())]),
});

export const UiTabs = defineComponent({
  name: "UiTabs",
  props: { tabs: { type: Array as PropType<{ id: string; label: string }[]>, required: true },
           modelValue: { type: String, required: true }, label: { type: String, required: true } },
  emits: ["update:modelValue"],
  setup: (p, { emit }) => () => h("div", { class: "ui-tabs", role: "tablist", "aria-label": p.label },
    p.tabs.map(t => h("button", { type: "button", role: "tab", class: "ui-tab", "aria-selected": String(t.id === p.modelValue),
      onClick: () => emit("update:modelValue", t.id) }, t.label))),
});

export const UiDialog = defineComponent({
  name: "UiDialog", props: { open: Boolean, title: { type: String, required: true } },
  emits: ["close"],
  setup(p, { slots, emit }) {
    const el = ref<HTMLDialogElement | null>(null);
    const sync = () => {
      const d = el.value; if (!d) return;
      if (p.open && !d.open) { if (typeof d.showModal === "function") d.showModal(); else d.setAttribute("open", ""); }
      if (!p.open && d.open) { if (typeof d.close === "function") d.close(); else d.removeAttribute("open"); }
    };
    onMounted(sync); watch(() => p.open, sync);
    return () => h("dialog", { ref: el, class: "ui-dialog", "aria-label": p.title, onClose: () => emit("close"),
      onCancel: () => emit("close") }, p.open ? [h("div", { class: "ui-dialog-body" }, [h("h2", p.title), slots.default?.(),
      slots.actions ? h("div", { class: "ui-form-actions" }, slots.actions()) : null])] : []);
  },
});
