import { useEffect, useRef, useState, type ReactNode } from "react";
import { t, type Lang } from "../lib/i18n";
import { useFocusTrap } from "../lib/focusTrap";

interface Props {
  readBack: string;
  lang: Lang;
  onAnswer: (utterance: string) => void;
  /** When the confirmation lapses (server timeout). Shown as a countdown; never a hidden limit. */
  expiresAt?: string | null;
  /** Ask for more time: re-reads the question; the server keeps its own limit. */
  onRepeat?: () => void;
  /** Optional hold-to-talk control so the answer can be spoken. */
  children?: ReactNode;
}

function secondsUntil(iso: string | null | undefined): number | null {
  if (!iso) return null;
  return Math.max(0, Math.round((Date.parse(iso) - Date.now()) / 1000));
}

/** Modal confirmation: focus is trapped inside; Escape = "No" (fail safe). */
export function ConfirmDialog({ readBack, lang, onAnswer, expiresAt, onRepeat, children }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const noRef = useRef<HTMLButtonElement>(null);
  const [typed, setTyped] = useState("");
  const [left, setLeft] = useState(() => secondsUntil(expiresAt));
  // Default focus on "No": an accidental Enter must never confirm.
  const onKeyDown = useFocusTrap(ref, noRef, () => onAnswer(t("no", "en")));

  useEffect(() => {
    if (!expiresAt) return;
    const id = setInterval(() => setLeft(secondsUntil(expiresAt)), 1000);
    return () => clearInterval(id);
  }, [expiresAt]);

  return (
    <div className="fixed inset-0 flex items-center justify-center overflow-y-auto bg-black/90 p-4">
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
        {left !== null && (
          // Not a live region: a ticking announcement every second would drown the screen reader.
          <p className="text-xl">
            {left} {t("secondsLeft", lang)}
          </p>
        )}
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
        {onRepeat && (
          <button type="button" className="btn btn-secondary w-full" onClick={onRepeat}>
            {t("repeat", lang)}
          </button>
        )}
        {children}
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
