import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";

type Theme = "dark" | "light";
type Density = "comfortable" | "compact";
interface Ctx { theme: Theme; toggle: () => void; setTheme: (t: Theme) => void; density: Density; setDensity: (d: Density) => void }

const ThemeCtx = createContext<Ctx | null>(null);

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setThemeState] = useState<Theme>(() => (localStorage.getItem("arrhub-theme") as Theme) || "dark");
  const [density, setDensityState] = useState<Density>(() => (localStorage.getItem("arrhub-density") as Density) || "comfortable");
  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    localStorage.setItem("arrhub-theme", theme);
  }, [theme]);
  useEffect(() => {
    document.documentElement.dataset.density = density;
    localStorage.setItem("arrhub-density", density);
  }, [density]);
  const toggle = useCallback(() => setThemeState((t) => (t === "dark" ? "light" : "dark")), []);
  return (
    <ThemeCtx.Provider value={{ theme, toggle, setTheme: setThemeState, density, setDensity: setDensityState }}>
      {children}
    </ThemeCtx.Provider>
  );
}

export function useTheme() {
  const c = useContext(ThemeCtx);
  if (!c) throw new Error("useTheme outside ThemeProvider");
  return c;
}
