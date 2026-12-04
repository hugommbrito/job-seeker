import { useSyncExternalStore } from "react";

/** Light, dark, or whatever the operating system is set to. */
export type Theme = "light" | "dark" | "system";

const KEY = "theme";
const DARK_QUERY = "(prefers-color-scheme: dark)";

function systemPrefersDark(): boolean {
  // jsdom and some embedded browsers have no matchMedia; they get the light theme.
  return typeof window.matchMedia === "function" && window.matchMedia(DARK_QUERY).matches;
}

/** The choice saved on this browser. Storage can be blocked, which reads as "system". */
export function storedTheme(): Theme {
  try {
    const value = window.localStorage.getItem(KEY);
    return value === "light" || value === "dark" ? value : "system";
  } catch {
    return "system";
  }
}

/** Put the theme on the document: the `dark` class the tokens key on, and the browser's own
 * colour scheme for scrollbars and form controls. */
function applyTheme(theme: Theme): void {
  const dark = theme === "dark" || (theme === "system" && systemPrefersDark());
  const root = document.documentElement;
  root.classList.toggle("dark", dark);
  root.style.colorScheme = dark ? "dark" : "light";
}

// One theme for the whole page. Every switch reads and writes this, so two of them (the rail's
// and the phone drawer's) can never disagree, and only one listener follows the OS.
let current: Theme | null = null;
const listeners = new Set<() => void>();

function currentTheme(): Theme {
  current ??= storedTheme();
  return current;
}

function change(next: Theme): void {
  current = next;
  applyTheme(next);
  for (const listener of listeners) listener();
}

/** Choose a theme and keep it on this browser. */
export function setTheme(next: Theme): void {
  try {
    if (next === "system") window.localStorage.removeItem(KEY);
    else window.localStorage.setItem(KEY, next);
  } catch {
    // Not saved; it still applies until the page is reloaded.
  }
  change(next);
}

/**
 * Apply the saved theme before the first render, then keep it current: follow the OS while on
 * "system", and follow a choice made in another tab of the same app.
 */
export function startTheme(): void {
  applyTheme(currentTheme());
  if (typeof window.matchMedia === "function") {
    window.matchMedia(DARK_QUERY).addEventListener("change", () => {
      if (currentTheme() === "system") applyTheme("system");
    });
  }
  window.addEventListener("storage", (event) => {
    if (event.key === KEY || event.key === null) change(storedTheme());
  });
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** The current theme and the setter that saves it. */
export function useTheme(): [Theme, (theme: Theme) => void] {
  return [useSyncExternalStore(subscribe, currentTheme), setTheme];
}
