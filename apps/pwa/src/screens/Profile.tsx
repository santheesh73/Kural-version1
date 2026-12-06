import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Announcer } from "../components/Announcer";
import { deleteProfile, listProfile, setProfile } from "../lib/api";
import { useAuth } from "../lib/auth";
import { t, type Key } from "../lib/i18n";
import { useSettings } from "../lib/settings";

// Fields the practice/live skills read from the profile (skills' `profile_field`).
const FIELDS: [string, Key][] = [
  ["service_number", "fieldServiceNumber"],
  ["phone", "fieldPhone"],
];

/** Saved details. The server only ever returns the last 4 characters; the full value
 *  is typed once, sent, and the input cleared (never kept in React state). */
export function Profile() {
  const { prefs } = useSettings();
  const lang = prefs.lang;
  const { withReauth } = useAuth();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["profile"], queryFn: listProfile, gcTime: 0 });
  const [field, setField] = useState(FIELDS[0]?.[0] ?? "service_number");
  const valueRef = useRef<HTMLInputElement>(null);
  const [msg, setMsg] = useState("");
  const name = (f: string) => {
    const k = FIELDS.find(([id]) => id === f)?.[1];
    return k ? t(k, lang) : f;
  };

  const save = async () => {
    const el = valueRef.current;
    const v = el?.value.trim() ?? "";
    if (!el || !v) return;
    el.value = "";
    try {
      // Changing saved details is sensitive: the server may ask for a fresh passkey/OTP.
      await withReauth(() => setProfile(field, v));
      setMsg(t("saved", lang));
      await qc.invalidateQueries({ queryKey: ["profile"] });
    } catch {
      setMsg(t("connectionError", lang));
    }
  };
  const remove = async (f: string) => {
    try {
      await deleteProfile(f); // removing data never needs re-auth
      setMsg(t("removed", lang));
      await qc.invalidateQueries({ queryKey: ["profile"] });
    } catch {
      setMsg(t("connectionError", lang));
    }
  };

  return (
    <section aria-labelledby="profile-title" className="space-y-6">
      <h1 id="profile-title" className="text-3xl font-black">
        {t("profile", lang)}
      </h1>
      <p className="text-xl">{t("profileIntro", lang)}</p>
      {q.data?.length === 0 && <p className="text-xl">{t("noProfile", lang)}</p>}
      <ul className="space-y-4">
        {q.data?.map((p) => (
          <li
            key={p.field}
            className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border-2 border-white/50 p-4"
          >
            <span className="text-xl">
              {name(p.field)}: {t("endingIn", lang)} {p.last4.split("").join(" ")}
            </span>
            <button
              type="button"
              className="btn btn-secondary"
              aria-label={`${t("remove", lang)}: ${name(p.field)}`}
              onClick={() => void remove(p.field)}
            >
              {t("remove", lang)}
            </button>
          </li>
        ))}
      </ul>
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label htmlFor="profile-field" className="block text-xl">
          {t("field", lang)}
        </label>
        <select
          id="profile-field"
          value={field}
          onChange={(e) => setField(e.target.value)}
          className="min-h-12 w-full rounded-xl bg-white px-3 text-xl text-black"
        >
          {FIELDS.map(([id, k]) => (
            <option key={id} value={id}>
              {t(k, lang)}
            </option>
          ))}
        </select>
        <label htmlFor="profile-value" className="block text-xl">
          {t("value", lang)}
        </label>
        <input
          ref={valueRef}
          id="profile-value"
          inputMode="numeric"
          autoComplete="off"
          maxLength={64}
          className="min-h-12 w-full rounded-xl bg-white px-3 text-xl text-black"
        />
        <button type="submit" className="btn btn-primary w-full">
          {t("save", lang)}
        </button>
      </form>
      <Announcer message={msg} />
    </section>
  );
}
