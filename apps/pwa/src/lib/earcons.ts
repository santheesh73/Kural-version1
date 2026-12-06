/** Short non-speech sounds + vibration so users know what is happening without
 *  looking: start/stop listening, done, needs you, error. Off when the user turns
 *  "sounds" off. Each sound has a distinct pitch *and* rhythm (not pitch alone). */

export type Earcon = "start" | "stop" | "success" | "attention" | "error";

const TONES: Record<Earcon, [number, number][]> = {
  start: [
    [660, 0.08],
    [880, 0.1],
  ],
  stop: [
    [880, 0.08],
    [660, 0.1],
  ],
  success: [
    [523, 0.1],
    [659, 0.1],
    [784, 0.16],
  ],
  attention: [
    [740, 0.12],
    [0, 0.06],
    [740, 0.12],
  ],
  error: [[330, 0.25]],
};
const BUZZ: Record<Earcon, number | number[]> = {
  start: 30,
  stop: 15,
  success: [20, 40, 20],
  attention: [60, 60, 60],
  error: 200,
};

let ctx: AudioContext | null = null;

export function earcon(kind: Earcon, enabled: boolean): void {
  if (!enabled) return;
  if (typeof navigator !== "undefined" && "vibrate" in navigator) navigator.vibrate(BUZZ[kind]);
  const AC = typeof window !== "undefined" ? window.AudioContext : undefined;
  if (!AC) return;
  try {
    ctx ??= new AC();
    let at = ctx.currentTime;
    for (const [hz, dur] of TONES[kind]) {
      if (hz > 0) {
        const o = ctx.createOscillator();
        const g = ctx.createGain();
        o.frequency.value = hz;
        g.gain.setValueAtTime(0.15, at);
        g.gain.exponentialRampToValueAtTime(0.001, at + dur);
        o.connect(g).connect(ctx.destination);
        o.start(at);
        o.stop(at + dur);
      }
      at += dur;
    }
  } catch {
    /* audio is a nicety; never break the flow */
  }
}
