import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import type { Lang } from "./i18n";

export interface Prefs {
  lang: Lang;
  rate: number;
  digitByDigit: boolean;
}

const DEFAULTS: Prefs = { lang: "ta", rate: 0.9, digitByDigit: true };
const KEY = "kural.prefs"; // preferences only — never user data

interface Ctx {
  prefs: Prefs;
  setPrefs: (p: Prefs) => void;
}
const SettingsCtx = createContext<Ctx>({ prefs: DEFAULTS, setPrefs: () => {} });

function load(): Prefs {
  try {
    return { ...DEFAULTS, ...(JSON.parse(localStorage.getItem(KEY) ?? "{}") as Partial<Prefs>) };
  } catch {
    return DEFAULTS;
  }
}

export function SettingsProvider({ children }: { children: ReactNode }) {
  const [prefs, setPrefs] = useState<Prefs>(load);
  useEffect(() => {
    localStorage.setItem(KEY, JSON.stringify(prefs));
    document.documentElement.lang = prefs.lang;
  }, [prefs]);
  return <SettingsCtx.Provider value={{ prefs, setPrefs }}>{children}</SettingsCtx.Provider>;
}

export const useSettings = () => useContext(SettingsCtx);
