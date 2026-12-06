import { useRef, type FormEvent } from "react";
import { t, type Lang } from "../lib/i18n";

interface Props {
  label: string;
  lang: Lang;
  onSubmit: (value: string) => Promise<void>;
  /** Defaults to the secret-number screen (hidden digits, one-time-code autofill). */
  title?: string;
  inputKind?: "numeric" | "text";
  /** A CAPTCHA answer is not a secret to the user, so it can be shown while typed. */
  visible?: boolean;
}

/** One-time secret entry. The value is kept in the DOM input only (uncontrolled),
 *  never in React state, never logged, and is cleared right after submit. */
export function SecretEntry({
  label,
  lang,
  onSubmit,
  title,
  inputKind = "numeric",
  visible = false,
}: Props) {
  const ref = useRef<HTMLInputElement>(null);

  async function handle(e: FormEvent) {
    e.preventDefault();
    const el = ref.current;
    if (!el || !el.value) return;
    const v = el.value;
    el.value = "";
    await onSubmit(v);
  }

  return (
    <form onSubmit={handle} className="space-y-4" aria-labelledby="secret-title">
      <h2 id="secret-title" className="text-3xl font-bold">
        {title ?? t("secretTitle", lang)}
      </h2>
      <label htmlFor="secret" className="block text-2xl">
        {label}
      </label>
      <input
        ref={ref}
        id="secret"
        name="secret"
        type={visible ? "text" : "password"}
        inputMode={inputKind}
        autoComplete={visible ? "off" : "one-time-code"}
        autoCapitalize="off"
        autoCorrect="off"
        spellCheck={false}
        className="min-h-16 w-full rounded-xl bg-white px-4 text-4xl tracking-widest text-black"
      />
      <button type="submit" className="btn btn-primary w-full">
        {t("submit", lang)}
      </button>
    </form>
  );
}
