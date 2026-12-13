// Factory UI tokens as a Tailwind preset (Tailwind 3: presets: [require("./ui/factory-preset.js")]).
// Tailwind 4: import "factory-ui.css" first, then use the same names via @theme (see tailwind/theme.css).
// The colours read the CSS variables of factory-ui.css, so light/dark keeps working.
module.exports = {
  darkMode: ["class", '[data-theme="dark"]'],
  theme: {
    extend: {
      colors: {
        bg: "var(--ui-bg)", surface: "var(--ui-surface)", "surface-2": "var(--ui-surface-2)",
        border: "var(--ui-border)", text: "var(--ui-text)", muted: "var(--ui-text-muted)",
        primary: { DEFAULT: "var(--ui-primary)", hover: "var(--ui-primary-hover)", soft: "var(--ui-primary-soft)",
                   foreground: "var(--ui-on-primary)" },
        success: { DEFAULT: "var(--ui-success)", soft: "var(--ui-success-soft)" },
        warning: { DEFAULT: "var(--ui-warning)", soft: "var(--ui-warning-soft)" },
        danger: { DEFAULT: "var(--ui-danger)", soft: "var(--ui-danger-soft)" },
        info: { DEFAULT: "var(--ui-info)", soft: "var(--ui-info-soft)" },
      },
      borderRadius: { sm: "var(--ui-radius-sm)", DEFAULT: "var(--ui-radius)", lg: "var(--ui-radius-lg)" },
      boxShadow: { sm: "var(--ui-shadow-sm)", DEFAULT: "var(--ui-shadow)", lg: "var(--ui-shadow-lg)" },
      fontFamily: { sans: "var(--ui-font)", mono: "var(--ui-mono)" },
      maxWidth: { page: "var(--ui-max)" },
    },
  },
};
