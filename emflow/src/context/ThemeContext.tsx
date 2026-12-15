// src/context/ThemeContext.tsx
//
// Widget-scoped theme. Unlike the ScipionWeb app, this never touches the host
// page: no classes on <html>/<body>, no stylesheet rewriting. The "dark" class
// is only toggled on the widget shell element (.emflow-root). The theme chosen
// in the widget (toggleTheme) is remembered in localStorage (THEME_STORAGE_KEY)
// and used instead of the host page's ("auto"). A host that gives a theme
// ("light" or "dark": it has its own, e.g. EMhub's OTF dashboard) gets it,
// whatever was chosen in the widget on another page. Every theme change is
// told to the host with a window event (THEME_EVENT, detail {theme}), so a
// page can follow it (EMhub darkens its content area), and the host can set
// the theme with SET_THEME_EVENT (the light / dark switch of the EMhub top bar).

import type React from "react";
import { createContext, useCallback, useContext, useEffect, useState } from "react";

export type Theme = "light" | "dark";
export type ThemeMode = Theme | "auto";

type ThemeContextType = {
  theme: Theme;
  toggleTheme: () => void;
  setThemeMode: (theme: ThemeMode) => void;
};

const ThemeContext = createContext<ThemeContextType | undefined>(undefined);

/** True when the host page declares a dark theme on <html> or <body>. */
export function getHostIsDark(): boolean {
  if (typeof document === "undefined") return false;
  const html = document.documentElement;
  const body = document.body;
  return Boolean(
    html.classList.contains("dark") ||
      html.getAttribute("data-theme") === "dark" ||
      body?.classList.contains("dark") ||
      body?.getAttribute("data-theme") === "dark",
  );
}

const THEME_STORAGE_KEY = "emflow:theme";
export const THEME_EVENT = "emflow:themechange";
export const SET_THEME_EVENT = "emflow:settheme";

/** The theme chosen in the widget, if any (storage might be unavailable). */
function readStoredTheme(): Theme | null {
  try {
    const value = localStorage.getItem(THEME_STORAGE_KEY);
    return value === "light" || value === "dark" ? value : null;
  } catch {
    return null;
  }
}

function storeTheme(theme: Theme) {
  try {
    localStorage.setItem(THEME_STORAGE_KEY, theme);
  } catch {
    // Not remembered (e.g. storage blocked)
  }
}

/** The mode at first: the host's theme when it gives one, else the theme
 * chosen in the widget, else the host page's ("auto"). */
function firstMode(mode: ThemeMode): ThemeMode {
  return mode === "auto" ? readStoredTheme() ?? mode : mode;
}

function resolveTheme(mode: ThemeMode): Theme {
  return mode === "auto" ? (getHostIsDark() ? "dark" : "light") : mode;
}

type ThemeProviderProps = {
  /** "auto" follows the host page (class/data-theme "dark" on html/body),
   * unless a theme was chosen in the widget; "light" / "dark": that one. */
  mode?: ThemeMode;
  /** Elements that receive the "dark" class (widget shell and overlay root). */
  rootElements?: HTMLElement[];
  children: React.ReactNode;
};

export const ThemeProvider: React.FC<ThemeProviderProps> = ({
  mode: initialMode = "auto",
  rootElements,
  children,
}) => {
  const [mode, setMode] = useState<ThemeMode>(() => firstMode(initialMode));
  const [theme, setTheme] = useState<Theme>(() => resolveTheme(firstMode(initialMode)));

  // The theme chosen in the widget wins over the host page's, not over a
  // theme the host gives
  useEffect(() => setMode(firstMode(initialMode)), [initialMode]);

  // followHostThemeWhenAuto
  useEffect(() => {
    setTheme(resolveTheme(mode));
    if (mode !== "auto" || typeof document === "undefined") return;

    const observer = new MutationObserver(() => setTheme(resolveTheme("auto")));
    const opts = { attributes: true, attributeFilter: ["class", "data-theme"] };
    observer.observe(document.documentElement, opts);
    if (document.body) observer.observe(document.body, opts);
    return () => observer.disconnect();
  }, [mode]);

  // applyThemeToWidgetRootOnly
  useEffect(() => {
    rootElements?.forEach((el) => el.classList.toggle("dark", theme === "dark"));
  }, [rootElements, theme]);

  // followHostThemeSwitch: the host page sets the theme with SET_THEME_EVENT
  // (detail {theme}), e.g. the light / dark switch of the EMhub top bar. The
  // host remembers the choice (same storage key), so it is not stored here.
  useEffect(() => {
    if (typeof window === "undefined") return;
    const onSetTheme = (e: Event) => {
      const next = (e as CustomEvent<{ theme?: string }>).detail?.theme;
      if (next === "light" || next === "dark") setMode(next);
    };
    window.addEventListener(SET_THEME_EVENT, onSetTheme);
    return () => window.removeEventListener(SET_THEME_EVENT, onSetTheme);
  }, []);

  // tellHostTheTheme (the host page decides what to do with it)
  useEffect(() => {
    if (typeof window === "undefined") return;
    window.dispatchEvent(new CustomEvent(THEME_EVENT, { detail: { theme } }));
  }, [theme]);

  const setThemeMode = useCallback((next: ThemeMode) => setMode(next), []);
  const toggleTheme = useCallback(() => {
    const next: Theme = theme === "dark" ? "light" : "dark";
    storeTheme(next);
    setMode(next);
  }, [theme]);

  return (
    <ThemeContext.Provider value={{ theme, toggleTheme, setThemeMode }}>
      {children}
    </ThemeContext.Provider>
  );
};

export const useTheme = () => {
  const context = useContext(ThemeContext);

  if (context === undefined) {
    throw new Error("useTheme must be used within a ThemeProvider");
  }

  return context;
};
