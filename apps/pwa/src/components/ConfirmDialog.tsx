import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { t, type Lang } from "../lib/i18n";

interface Props {
  readBack: string;
  lang: Lang;
  onAnswer: (utterance: string) => void;
}

/** Modal confirmation: focus is trapped inside; Escape = "No" (fail safe). */
export function ConfirmDialog({ readBack, lang, onAnswer }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const noRef = useRef<HTMLButtonElement>(null);
  const [typed, setTyped] = useState("");

  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    // Default focus on "No": an accidental Enter must never confirm.
    noRef.current?.focus();
    return () => prev?.focus();
  }, []);

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key === "Escape") {
      e.preventDefault();
      onAnswer(t("no", "en"));
      return;
    }
    if (e.key !== "Tab" || !ref.current) return;
    const items = ref.current.querySelectorAll<HTMLElement>("button, input");
    const first = items[0];
    const last = items[items.length - 1];
    if (!first || !last) return;
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  }

  return (
    <div className="fixed inset-0 flex items-center justify-center bg-black/90 p-4">
      {/* Keydown on the dialog implements the focus trap + Escape=No (WAI-ARIA dialog pattern). */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions */}
      <div
        ref={ref}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="confirm-title"
        aria-describedby="confirm-readback"
        onKeyDown={onKeyDown}
        className="w-full max-w-xl space-y-6 rounded-3xl border-4 border-yellow-300 bg-black p-6"
      >
        <h2 id="confirm-title" className="text-3xl font-bold">
          {t("confirmTitle", lang)}
        </h2>
        <p id="confirm-readback" className="text-2xl">
          {readBack}
        </p>
        <div className="grid grid-cols-2 gap-4">
          <button
            type="button"
            className="btn btn-primary h-24 text-3xl"
            onClick={() => onAnswer("yes")}
          >
            {t("yes", lang)}
          </button>
          <button
            ref={noRef}
            type="button"
            className="btn btn-danger h-24 text-3xl"
            onClick={() => onAnswer("no")}
          >
            {t("no", lang)}
          </button>
        </div>
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (typed.trim()) onAnswer(typed);
            setTyped("");
          }}
        >
          <label htmlFor="confirm-typed" className="sr-only">
            {t("sayOrType", lang)}
          </label>
          <input
            id="confirm-typed"
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
            placeholder={t("sayOrType", lang)}
            className="min-h-12 flex-1 rounded-xl bg-white px-3 text-xl text-black"
          />
          <button type="submit" className="btn btn-secondary">
            {t("send", lang)}
          </button>
        </form>
      </div>
    </div>
  );
}
