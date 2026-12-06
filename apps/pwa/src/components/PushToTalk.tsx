import { useRef, useState, type KeyboardEvent } from "react";
import { earcon } from "../lib/earcons";
import { t, type Lang } from "../lib/i18n";
import { useSettings } from "../lib/settings";
import { Recorder, VoiceUnavailable, type Heard } from "../lib/voice";

export interface Utterance {
  text: string;
  /** STT confidence for spoken input; undefined for typed text. */
  confidence?: number | null;
  spoken: boolean;
  command?: Heard["command"];
}

interface Props {
  lang: Lang;
  onUtterance: (u: Utterance) => void;
  /** Shown when the mic can't be used (permission, no device, provider down). */
  onVoiceProblem?: (message: string) => void;
  label?: string;
  /** Hide the text box when the surrounding screen already has one (e.g. Confirm). */
  textFallback?: boolean;
}

/** One large hold-to-talk control (press-and-hold on touch, hold Space/Enter on a
 *  keyboard) plus the permanent text fallback underneath. Earcons + haptics mark
 *  start and stop. */
export function PushToTalk({
  lang,
  onUtterance,
  onVoiceProblem,
  label,
  textFallback = true,
}: Props) {
  const { prefs } = useSettings();
  const [holding, setHolding] = useState(false);
  const [text, setText] = useState("");
  const rec = useRef<Recorder | null>(null);
  const starting = useRef<Promise<void> | null>(null);

  const problem = (key: "micUnavailable" | "voiceDown" | "heardNothing") => {
    earcon("error", prefs.sounds);
    onVoiceProblem?.(t(key, lang));
    // Move to the nearest text box so typing is one step away.
    (document.getElementById("utterance") ?? document.getElementById("confirm-typed"))?.focus();
  };

  const start = () => {
    if (holding) return;
    setHolding(true);
    earcon("start", prefs.sounds);
    const r = new Recorder();
    rec.current = r;
    starting.current = r.start(lang, prefs.dialect).catch(() => {
      rec.current = null;
      setHolding(false);
      problem("micUnavailable");
    });
  };

  const stop = async () => {
    if (!holding) return;
    setHolding(false);
    earcon("stop", prefs.sounds);
    await starting.current;
    const r = rec.current;
    rec.current = null;
    if (!r) return;
    try {
      const heard = await r.stop();
      if (heard.silence || !heard.text) {
        problem("heardNothing");
        return;
      }
      onUtterance({
        text: heard.text,
        confidence: heard.confidence,
        spoken: true,
        command: heard.command,
      });
    } catch (e) {
      problem(e instanceof VoiceUnavailable ? "voiceDown" : "micUnavailable");
    }
  };

  const keyDown = (e: KeyboardEvent) => {
    if ((e.key === " " || e.key === "Enter") && !e.repeat) {
      e.preventDefault();
      start();
    }
  };
  const keyUp = (e: KeyboardEvent) => {
    if (e.key === " " || e.key === "Enter") void stop();
  };

  return (
    <div className="space-y-6">
      <button
        type="button"
        aria-pressed={holding}
        onPointerDown={start}
        onPointerUp={() => void stop()}
        onPointerLeave={() => void stop()}
        onKeyDown={keyDown}
        onKeyUp={keyUp}
        onContextMenu={(e) => e.preventDefault()}
        className="mx-auto flex aspect-square w-72 max-w-full motion-safe:transition-transform aria-pressed:scale-95 touch-none select-none items-center justify-center rounded-full bg-yellow-300 p-6 text-center text-3xl font-black text-black"
      >
        {holding ? t("listening", lang) : (label ?? t("holdToTalk", lang))}
      </button>
      {/* The text box is a permanent accessibility option, not a dev tool. */}
      {textFallback && (
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            const v = text.trim();
            if (!v) return;
            setText("");
            onUtterance({ text: v, spoken: false });
          }}
        >
          <label htmlFor="utterance" className="sr-only">
            {t("typeInstead", lang)}
          </label>
          <input
            id="utterance"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder={t("typeInstead", lang)}
            autoComplete="off"
            className="min-h-12 flex-1 rounded-xl bg-white px-3 text-xl text-black"
          />
          <button type="submit" className="btn btn-secondary">
            {t("send", lang)}
          </button>
        </form>
      )}
    </div>
  );
}
