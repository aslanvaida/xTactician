// Theme preference: dark by default, light available. Stored per viewer when storage works.
export type Theme = "dark" | "light";
const KEY = "xt-theme";

function read(): Theme {
  try {
    return localStorage.getItem(KEY) === "light" ? "light" : "dark";
  } catch {
    return "dark";
  }
}

class ThemeStore {
  value = $state<Theme>(typeof document === "undefined" ? "dark" : read());
  constructor() {
    if (typeof document !== "undefined") document.documentElement.dataset.theme = this.value;
  }
  toggle() {
    this.value = this.value === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = this.value;
    try {
      localStorage.setItem(KEY, this.value);
    } catch {
      /* private mode: keep it for this page only */
    }
  }
}

export const theme = new ThemeStore();
