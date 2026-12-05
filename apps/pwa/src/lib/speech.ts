import { tts } from "./api";
import type { Lang } from "./i18n";

/** Everything Kural says is also shown as text (the caller renders it); this only
 *  handles the audio. Server TTS when enabled (better Tamil, numbers rewritten for
 *  listening), else the browser's voice; server failure falls back to the browser. */

let last: { text: string; lang: Lang } | null = null;
let audio: HTMLAudioElement | null = null;

export interface SpeakOpts {
  server?: boolean;
  spellOut?: boolean;
}

function browserSpeak(text: string, lang: Lang, rate: number): void {
  if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
  const u = new SpeechSynthesisUtterance(text);
  u.lang = lang === "ta" ? "ta-IN" : "en-IN";
  u.rate = rate;
  window.speechSynthesis.cancel();
  window.speechSynthesis.speak(u);
}

export function stopSpeaking(): void {
  audio?.pause();
  audio = null;
  if (typeof window !== "undefined" && "speechSynthesis" in window) window.speechSynthesis.cancel();
}

export function speak(text: string, lang: Lang, rate: number, opts: SpeakOpts = {}): void {
  if (!text) return;
  last = { text, lang };
  stopSpeaking();
  if (!opts.server && !opts.spellOut) {
    browserSpeak(text, lang, rate);
    return;
  }
  // Server voice (or spell-out, which only the server's number speech does well).
  tts(text.slice(0, 500), lang, Math.min(1.5, Math.max(0.5, rate)), !!opts.spellOut)
    .then((blob) => {
      const url = URL.createObjectURL(blob);
      audio = new Audio(url);
      audio.onended = () => URL.revokeObjectURL(url);
      return audio.play();
    })
    .catch(() => browserSpeak(text, lang, rate));
}

/** "Repeat", "slower", "spell out": say the last line again. */
export function repeatLast(rate: number, opts: SpeakOpts = {}): string | null {
  if (!last) return null;
  speak(last.text, last.lang, rate, opts);
  return last.text;
}

export function vibrate(ms: number | number[]): void {
  if (typeof navigator !== "undefined" && "vibrate" in navigator) navigator.vibrate(ms);
}
