import { socket } from "./api";
import type { Lang } from "./i18n";
import type { Dialect } from "./settings";

/** Push-to-talk recorder: streams microphone audio to WS /voice/stream while the
 *  button is held, sends {"type":"end"} on release and resolves with the server's
 *  transcript (normalised, with any local command). Audio never touches storage. */

export interface Heard {
  text: string;
  confidence: number | null;
  command: "repeat" | "slower" | "faster" | "spell_out" | "stop" | null;
  silence: boolean;
}

export class VoiceUnavailable extends Error {}

const TYPES = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"];

export const micSupported = (): boolean =>
  typeof navigator !== "undefined" &&
  !!navigator.mediaDevices?.getUserMedia &&
  typeof window !== "undefined" &&
  "MediaRecorder" in window;

export class Recorder {
  private ws: WebSocket | null = null;
  private rec: MediaRecorder | null = null;
  private stream: MediaStream | null = null;
  private result: Promise<Heard> | null = null;
  private opened: Promise<void> | null = null;

  async start(lang: Lang, dialect: Dialect): Promise<void> {
    if (!micSupported()) throw new VoiceUnavailable("no microphone API");
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      throw new VoiceUnavailable("microphone permission denied");
    }
    const mime = TYPES.find((t) => MediaRecorder.isTypeSupported(t)) ?? "";
    const base = (mime || "audio/webm").split(";")[0] ?? "audio/webm";
    const q = new URLSearchParams({ lang, type: base, ...(dialect ? { dialect } : {}) });
    const ws = socket(`/voice/stream?${q.toString()}`);
    ws.binaryType = "arraybuffer";
    this.ws = ws;
    this.opened = new Promise((resolve, reject) => {
      ws.onopen = () => resolve();
      ws.onerror = () => reject(new VoiceUnavailable("voice socket failed"));
    });
    this.result = new Promise((resolve, reject) => {
      ws.onmessage = (m) => {
        const msg = JSON.parse(String(m.data)) as { type: string } & Partial<Heard>;
        if (msg.type === "transcript") {
          resolve({
            text: msg.text ?? "",
            confidence: msg.confidence ?? null,
            command: msg.command ?? null,
            silence: !!msg.silence,
          });
        } else if (msg.type === "error") {
          reject(new VoiceUnavailable(String((msg as { code?: string }).code)));
        }
      };
      ws.onclose = () => reject(new VoiceUnavailable("voice socket closed"));
    });
    // A late rejection must not surface as "unhandled" if the user cancels first.
    this.result.catch(() => undefined);
    const rec = new MediaRecorder(this.stream, mime ? { mimeType: mime } : undefined);
    this.rec = rec;
    rec.ondataavailable = async (e) => {
      if (e.data.size === 0) return;
      await this.opened;
      if (ws.readyState === WebSocket.OPEN) ws.send(await e.data.arrayBuffer());
    };
    rec.start(250);
  }

  /** Release: flush the last chunk, ask for the transcript. */
  async stop(): Promise<Heard> {
    const rec = this.rec;
    const ws = this.ws;
    if (!rec || !ws || !this.result) throw new VoiceUnavailable("not recording");
    await new Promise<void>((resolve) => {
      rec.onstop = () => resolve();
      rec.stop();
    });
    this.stream?.getTracks().forEach((tr) => tr.stop());
    await this.opened;
    // Let the final dataavailable handler send its chunk before "end".
    await new Promise((r) => setTimeout(r, 50));
    ws.send(JSON.stringify({ type: "end" }));
    try {
      return await this.result;
    } finally {
      ws.close();
      this.reset();
    }
  }

  cancel(): void {
    try {
      this.rec?.stop();
    } catch {
      /* already stopped */
    }
    this.stream?.getTracks().forEach((tr) => tr.stop());
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify({ type: "cancel" }));
    this.ws?.close();
    this.reset();
  }

  private reset(): void {
    this.ws = null;
    this.rec = null;
    this.stream = null;
    this.result = null;
    this.opened = null;
  }
}
