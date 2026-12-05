import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Announcer } from "../components/Announcer";
import {
  deleteAccount,
  listDevices,
  revokeDevice,
  setOtpPhone,
  signOut,
  withdrawConsent,
} from "../lib/api";
import { useAuth } from "../lib/auth";
import { useFocusTrap } from "../lib/focusTrap";
import { t } from "../lib/i18n";
import { useSettings } from "../lib/settings";

/** Data & privacy: consent state + withdraw, backup sign-in phone, devices, delete. */
export function Privacy() {
  const { prefs } = useSettings();
  const lang = prefs.lang;
  const { me, reload, withReauth } = useAuth();
  const qc = useQueryClient();
  const devices = useQuery({ queryKey: ["devices"], queryFn: listDevices, gcTime: 0 });
  const [phone, setPhone] = useState("");
  const [msg, setMsg] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);

  const run = async (fn: () => Promise<unknown>, ok: string) => {
    try {
      await fn();
      setMsg(ok);
    } catch {
      setMsg(t("connectionError", lang));
    }
  };

  return (
    <section aria-labelledby="privacy-title" className="space-y-8">
      <h1 id="privacy-title" className="text-3xl font-black">
        {t("privacy", lang)}
      </h1>
      <p className="text-xl">{t("privacyIntro", lang)}</p>

      <div className="space-y-3">
        <p className="text-xl">
          {me?.consent_granted ? t("consentGiven", lang) : t("consentNotGiven", lang)}
        </p>
        {me?.consent_granted && (
          <button
            type="button"
            className="btn btn-secondary w-full"
            onClick={() =>
              void run(
                async () => {
                  await withdrawConsent();
                  await reload(); // the router then shows the consent screen again
                },
                t("consentNotGiven", lang),
              )
            }
          >
            {t("withdraw", lang)}
          </button>
        )}
      </div>

      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (!phone.trim()) return;
          void run(
            async () => {
              await withReauth(() => setOtpPhone(phone.trim()));
              setPhone("");
              await reload();
            },
            t("saved", lang),
          );
        }}
      >
        <label htmlFor="backup-phone" className="block text-xl">
          {t("backupPhone", lang)}
        </label>
        <input
          id="backup-phone"
          value={phone}
          onChange={(e) => setPhone(e.target.value)}
          inputMode="tel"
          autoComplete="tel"
          className="min-h-12 w-full rounded-xl bg-white px-3 text-xl text-black"
        />
        <button type="submit" className="btn btn-secondary w-full">
          {t("save", lang)}
        </button>
      </form>

      <div className="space-y-3">
        <h2 className="text-2xl font-bold">{t("devices", lang)}</h2>
        <ul className="space-y-3">
          {devices.data?.map((d) => (
            <li
              key={d.id}
              className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border-2 border-white/50 p-4"
            >
              <span className="text-xl">
                {d.label}
                {d.current ? ` (${t("thisDevice", lang)})` : ""}
              </span>
              {!d.current && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  aria-label={`${t("removeDevice", lang)}: ${d.label}`}
                  onClick={() =>
                    void run(
                      async () => {
                        await withReauth(() => revokeDevice(d.id));
                        await qc.invalidateQueries({ queryKey: ["devices"] });
                      },
                      t("removed", lang),
                    )
                  }
                >
                  {t("removeDevice", lang)}
                </button>
              )}
            </li>
          ))}
        </ul>
      </div>

      <div className="space-y-3">
        <button type="button" className="btn btn-secondary w-full" onClick={() => void signOut()}>
          {t("signOut", lang)}
        </button>
        <button
          type="button"
          className="btn btn-danger w-full"
          onClick={() => setConfirmDelete(true)}
        >
          {t("deleteData", lang)}
        </button>
      </div>
      {confirmDelete && (
        <DeleteDialog
          onCancel={() => setConfirmDelete(false)}
          onConfirm={() => {
            setConfirmDelete(false);
            void run(
              async () => {
                await withReauth(deleteAccount);
                await signOut();
              },
              t("removed", lang),
            );
          }}
        />
      )}
      <Announcer message={msg} />
    </section>
  );
}

function DeleteDialog({ onCancel, onConfirm }: { onCancel: () => void; onConfirm: () => void }) {
  const { prefs } = useSettings();
  const lang = prefs.lang;
  const ref = useRef<HTMLDivElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  // Focus starts on Cancel; Escape cancels. Deleting needs a deliberate press.
  const onKeyDown = useFocusTrap(ref, cancelRef, onCancel);
  return (
    <div className="fixed inset-0 flex items-center justify-center bg-black/90 p-4">
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions */}
      <div
        ref={ref}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="delete-title"
        aria-describedby="delete-warning"
        onKeyDown={onKeyDown}
        className="w-full max-w-xl space-y-6 rounded-3xl border-4 border-red-400 bg-black p-6"
      >
        <h2 id="delete-title" className="text-3xl font-bold">
          {t("deleteData", lang)}
        </h2>
        <p id="delete-warning" className="text-2xl">
          {t("deleteWarning", lang)}
        </p>
        <div className="grid grid-cols-2 gap-4">
          <button ref={cancelRef} type="button" className="btn btn-secondary" onClick={onCancel}>
            {t("cancel", lang)}
          </button>
          <button type="button" className="btn btn-danger" onClick={onConfirm}>
            {t("deleteConfirm", lang)}
          </button>
        </div>
      </div>
    </div>
  );
}
