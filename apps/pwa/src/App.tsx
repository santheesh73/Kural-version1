import { NavLink, Route, Routes } from "react-router-dom";
import { t, type Key } from "./lib/i18n";
import { useSettings } from "./lib/settings";
import { Home } from "./screens/Home";
import { Practice } from "./screens/Practice";
import { Receipts } from "./screens/Receipts";
import { Run } from "./screens/Run";
import { Settings } from "./screens/Settings";

const NAV: [string, Key][] = [
  ["/", "home"],
  ["/receipts", "receipts"],
  ["/practice", "practice"],
  ["/settings", "settings"],
];

export function App() {
  const { prefs, setPrefs } = useSettings();
  return (
    <div className="mx-auto flex min-h-screen max-w-2xl flex-col gap-6 p-4">
      <header className="flex items-center justify-between gap-2">
        <nav aria-label={prefs.lang === "ta" ? "முதன்மை" : "Main"}>
          <ul className="flex flex-wrap gap-2">
            {NAV.map(([to, key]) => (
              <li key={to}>
                <NavLink to={to} className="btn btn-secondary text-lg">
                  {t(key, prefs.lang)}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
        <button
          type="button"
          className="btn btn-secondary"
          aria-label={prefs.lang === "ta" ? "Switch to English" : "தமிழுக்கு மாற்று"}
          onClick={() => setPrefs({ ...prefs, lang: prefs.lang === "ta" ? "en" : "ta" })}
        >
          {prefs.lang === "ta" ? "EN" : "த"}
        </button>
      </header>
      <main className="flex-1">
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/run/:runId" element={<Run />} />
          <Route path="/receipts" element={<Receipts />} />
          <Route path="/practice" element={<Practice />} />
          <Route path="/settings" element={<Settings />} />
        </Routes>
      </main>
    </div>
  );
}
