import { useState, type KeyboardEvent } from "react";
import { t, type Lang } from "../lib/i18n";
import { vibrate } from "../lib/speech";

interface Props {
  lang: Lang;
  onUtterance: (text: string) => void;
  devText: boolean;
}

/** One large hold-to-talk button (pointer, Space or Enter). Real STT is a TODO adapter;
 *  in dev a text field stands in for the microphone. */
export function PushToTalk({ lang, onUtterance, devText }: Props) {
  const [holding, setHolding] = useState(false);
  const [text, setText] = useState("");

  const start = () => {
    setHolding(true);
    vibrate(30);
  };
  const stop = () => {
    if (!holding) return;
    setHolding(false);
    vibrate(15);
    // TODO: hand recorded audio to the STT adapter. Dev path uses the text box.
  };
  const keyDown = (e: KeyboardEvent) => {
    if ((e.key === " " || e.key === "Enter") && !e.repeat) {
      e.preventDefault();
      start();
    }
  };
  const keyUp = (e: KeyboardEvent) => {
    if (e.key === " " || e.key === "Enter") stop();
  };

  return (
    <div className="space-y-6">
      <button
        type="button"
        aria-pressed={holding}
        onPointerDown={start}
        onPointerUp={stop}
        onPointerLeave={stop}
        onKeyDown={keyDown}
        onKeyUp={keyUp}
        className="mx-auto flex aspect-square w-72 max-w-full items-center justify-center rounded-full bg-yellow-300 p-6 text-center text-3xl font-black text-black"
      >
        {holding ? t("listening", lang) : t("holdToTalk", lang)}
      </button>
      {devText && (
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (text.trim()) onUtterance(text.trim());
          }}
        >
          <label htmlFor="dev-utterance" className="sr-only">
            {t("typeInstead", lang)}
          </label>
          <input
            id="dev-utterance"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder={t("typeInstead", lang)}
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
