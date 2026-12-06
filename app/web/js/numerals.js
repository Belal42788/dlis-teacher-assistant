// A teacher with an Arabic keyboard types ١٢ for 12. A number box refuses those digits, so mark boxes are text boxes that turn them into 12 as they are typed.
export const asciiDigits = (s) => String(s ?? "")
  .replace(/[٠-٩]/g, (d) => d.charCodeAt(0) - 0x660)
  .replace(/[۰-۹]/g, (d) => d.charCodeAt(0) - 0x6f0)
  .replace(/[٫،]/g, ".");

// A box for a mark: the keyboard shows the number pad, and Arabic-Indic digits become Western ones as they are typed.
export function markBox(h, attrs = {}) {
  const el = h("input", { type: "text", inputmode: "decimal", autocomplete: "off", dir: "ltr", ...attrs });
  el.addEventListener("input", () => { const v = asciiDigits(el.value); if (v !== el.value) el.value = v; });
  return el;
}
