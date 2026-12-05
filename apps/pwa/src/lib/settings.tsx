import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import type { Lang } from "./i18n";

export type Dialect = "" | "chennai" | "kongu" | "madurai" | "nellai";

export interface Prefs {
  lang: Lang;
  rate: number;
  digitByDigit: boolean;
  // Hint for speech recognition (sent with the voice stream; never personal data).
  dialect: Dialect;
  // Earcons + vibration on talk start/stop, success and errors.
  sounds: boolean;
  // Speak with the server's TTS voice; off = the browser's own voice.
  serverVoice: boolean;
  // Set once the user has chosen a language on the welcome screen.
  onboarded: boolean;
}

export const DEFAULTS: Prefs = {
  lang: "ta",
  rate: 0.9,
  digitByDigit: true,
  dialect: "",
  sounds: true,
  serverVoice: false,
  onboarded: false,
};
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
