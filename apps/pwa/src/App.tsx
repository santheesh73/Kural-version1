import type { ReactNode } from "react";
import { Navigate, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { ReauthDialog } from "./components/ReauthDialog";
import { useAuth } from "./lib/auth";
import { t, type Key } from "./lib/i18n";
import { useOnline } from "./lib/online";
import { useSettings } from "./lib/settings";
import { Documents } from "./screens/Documents";
import { Channels, Continue } from "./screens/Channels";
import { Consent } from "./screens/Consent";
import { Guardian } from "./screens/Guardian";
import { HelperApprove, HelperPair, HelperSecret } from "./screens/Helper";
import { Home } from "./screens/Home";
import { Offline } from "./screens/Offline";
import { Practice } from "./screens/Practice";
import { Privacy } from "./screens/Privacy";
import { Profile } from "./screens/Profile";
import { Receipts } from "./screens/Receipts";
import { Reminders } from "./screens/Reminders";
import { Form, Forms } from "./screens/Form";
import { Run } from "./screens/Run";
import { Settings } from "./screens/Settings";
import { Welcome } from "./screens/Welcome";

const NAV: [string, Key][] = [
  ["/", "home"],
  ["/receipts", "receipts"],
  ["/practice", "practice"],
  ["/profile", "profile"],
  ["/guardian", "guardian"],
  ["/forms", "forms"],
  ["/documents", "documents"],
  ["/reminders", "reminders"],
  ["/channels", "channels"],
  ["/settings", "settings"],
  ["/privacy", "privacy"],
];

/** Signed-in screens need consent first; nothing runs without it. */
function Gate({ children }: { children: ReactNode }) {
  const { status, me } = useAuth();
  if (status === "signed_out") return <Navigate to="/welcome" replace />;
  if (status === "loading" || !me) return null;
  if (!me.consent_granted) return <Navigate to="/consent" replace />;
  return <>{children}</>;
}

export function App() {
  const { prefs, setPrefs } = useSettings();
  const { status, me } = useAuth();
  const online = useOnline();
  const location = useLocation();
  const lang = prefs.lang;
  const full = status === "signed_in" && !!me?.consent_granted;
  // Helper pages work on the helper's own phone without a Kural account or consent.
  const helperPage = location.pathname.startsWith("/helper");

  return (
    <div className="mx-auto flex min-h-screen max-w-2xl flex-col gap-6 p-4">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:rounded-2xl focus:border-4 focus:border-white focus:p-3 focus:text-xl"
      >
        {lang === "ta" ? "முக்கிய உள்ளடக்கத்துக்குச் செல்" : "Skip to main content"}
      </a>
      <header className="flex items-start justify-between gap-2">
        {full && !helperPage ? (
          <nav aria-label={t("mainNav", lang)}>
            <ul className="flex flex-wrap gap-2">
              {NAV.map(([to, key]) => (
                <li key={to}>
                  {/* Current page: aria-current + underline + inverted colours, never colour alone. */}
                  <NavLink
                    to={to}
                    end={to === "/"}
                    className="btn btn-secondary text-lg aria-[current=page]:bg-white aria-[current=page]:text-black aria-[current=page]:underline"
                  >
                    {t(key, lang)}
                  </NavLink>
                </li>
              ))}
            </ul>
          </nav>
        ) : (
          <span />
        )}
        {/* Visible text = accessible name (WCAG 2.5.3), in its own language. */}
        <button
          type="button"
          className="btn btn-secondary"
          lang={lang === "ta" ? "en" : "ta"}
          onClick={() => setPrefs({ ...prefs, lang: lang === "ta" ? "en" : "ta" })}
        >
          {lang === "ta" ? "English" : "தமிழ்"}
        </button>
      </header>
      <main id="main" tabIndex={-1} className="flex-1">
        {!online ? (
          <Offline />
        ) : helperPage ? (
          <Routes>
            <Route path="/helper" element={<HelperPair />} />
            <Route path="/helper/approve" element={<HelperApprove />} />
            <Route path="/helper/secret" element={<HelperSecret />} />
            <Route path="*" element={<HelperPair />} />
          </Routes>
        ) : status === "loading" ? (
          <p role="status" className="text-2xl">
            {t("loading", lang)}
          </p>
        ) : (
          <Routes>
            <Route
              path="/welcome"
              element={status === "signed_in" ? <Navigate to="/" replace /> : <Welcome />}
            />
            <Route
              path="/consent"
              element={
                status !== "signed_in" ? (
                  <Navigate to="/welcome" replace />
                ) : me?.consent_granted ? (
                  <Navigate to="/" replace />
                ) : (
                  <Consent />
                )
              }
            />
            <Route
              path="/"
              element={
                <Gate>
                  <Home />
                </Gate>
              }
            />
            <Route
              path="/run/:runId"
              element={
                <Gate>
                  <Run />
                </Gate>
              }
            />
            <Route
              path="/receipts"
              element={
                <Gate>
                  <Receipts />
                </Gate>
              }
            />
            <Route
              path="/practice"
              element={
                <Gate>
                  <Practice />
                </Gate>
              }
            />
            <Route
              path="/profile"
              element={
                <Gate>
                  <Profile />
                </Gate>
              }
            />
            <Route
              path="/guardian"
              element={
                <Gate>
                  <Guardian />
                </Gate>
              }
            />
            <Route
              path="/documents"
              element={
                <Gate>
                  <Documents />
                </Gate>
              }
            />
            <Route
              path="/reminders"
              element={
                <Gate>
                  <Reminders />
                </Gate>
              }
            />
            <Route
              path="/channels"
              element={
                <Gate>
                  <Channels />
                </Gate>
              }
            />
            <Route
              path="/continue"
              element={
                <Gate>
                  <Continue />
                </Gate>
              }
            />
            <Route
              path="/forms"
              element={
                <Gate>
                  <Forms />
                </Gate>
              }
            />
            <Route
              path="/form/:id"
              element={
                <Gate>
                  <Form />
                </Gate>
              }
            />
            <Route
              path="/settings"
              element={
                <Gate>
                  <Settings />
                </Gate>
              }
            />
            <Route
              path="/privacy"
              element={
                <Gate>
                  <Privacy />
                </Gate>
              }
            />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        )}
      </main>
      <ReauthDialog />
    </div>
  );
}
