import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ChangeEvent } from "react";
import { Announcer } from "../components/Announcer";
import { RemindOffer } from "../components/RemindOffer";
import {
  deleteDocument,
  getDocument,
  listDocuments,
  uploadDocument,
  type DocumentView,
} from "../lib/api";
import { t, type Key } from "../lib/i18n";
import { photoIssues, type PhotoIssue } from "../lib/photoQuality";
import { useSettings } from "../lib/settings";
import { speak } from "../lib/speech";

const ISSUE_KEYS: Record<PhotoIssue, Key> = {
  dark: "photoDark",
  blurry: "photoBlurry",
  cutLeft: "photoCutLeft",
  cutRight: "photoCutRight",
  cutTop: "photoCutTop",
  cutBottom: "photoCutBottom",
};

function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(reader.error ?? new Error("read"));
    // A data URL is "data:<type>;base64,<payload>"; the server sniffs the type itself.
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] ?? "");
    reader.readAsDataURL(file);
  });
}

/** Grayscale pixels of a photo, small enough to check quickly; null where the browser
 *  can't decode in a canvas (then the photo is sent without the framing check). */
async function grayPixels(file: File): Promise<[Uint8ClampedArray, number, number] | null> {
  if (typeof createImageBitmap !== "function") return null;
  try {
    const bmp = await createImageBitmap(file);
    const scale = Math.min(1, 480 / Math.max(bmp.width, bmp.height));
    const w = Math.round(bmp.width * scale);
    const h = Math.round(bmp.height * scale);
    const canvas = document.createElement("canvas");
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    ctx.drawImage(bmp, 0, 0, w, h);
    const rgba = ctx.getImageData(0, 0, w, h).data;
    const gray = new Uint8ClampedArray(w * h);
    for (let i = 0; i < w * h; i++) {
      const px = (k: number) => rgba[4 * i + k] ?? 0;
      gray[i] = (px(0) * 299 + px(1) * 587 + px(2) * 114) / 1000;
    }
    return [gray, w, h];
  } catch {
    return null;
  }
}

/** Documents: upload a PDF or photograph a paper; Kural reads out the amounts, dates and
 *  numbers it found, each with where it is on the page. Nothing here can start a task. */
export function Documents() {
  const { prefs } = useSettings();
  const lang = prefs.lang;
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["documents"], queryFn: listDocuments, gcTime: 0 });
  const [doc, setDoc] = useState<DocumentView | null>(null);
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState<File | null>(null);

  function say(text: string) {
    setSaid(text);
    speak(text, lang, prefs.rate);
  }

  async function send(file: File, source: "upload" | "photo") {
    setBusy(true);
    setPending(null);
    say(t("documentReading", lang));
    try {
      const view = await uploadDocument(await fileToBase64(file), source);
      setDoc(view);
      say(view.explanation[lang]);
      await qc.invalidateQueries({ queryKey: ["documents"] });
    } catch {
      say(t("documentFailed", lang));
    } finally {
      setBusy(false);
    }
  }

  async function onPhoto(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    const px = await grayPixels(file);
    const issues = px ? photoIssues(...px) : [];
    if (issues.length) {
      // Framing guidance, said aloud: retake, or send it anyway.
      setPending(file);
      say(issues.map((i) => t(ISSUE_KEYS[i], lang)).join(" "));
      return;
    }
    await send(file, "photo");
  }

  async function onFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (file) await send(file, "upload");
  }

  async function open(id: string) {
    const view = await getDocument(id);
    setDoc(view);
    say(view.explanation[lang]);
  }

  async function remove(id: string) {
    await deleteDocument(id);
    if (doc?.document.id === id) setDoc(null);
    say(t("documentDeleted", lang));
    await qc.invalidateQueries({ queryKey: ["documents"] });
  }

  return (
    <section aria-labelledby="documents-title" className="space-y-6">
      <h1 id="documents-title" className="text-3xl font-black">
        {t("documents", lang)}
      </h1>
      <p className="text-xl">{t("documentsIntro", lang)}</p>
      <div className="flex flex-wrap gap-4">
        <label className="btn btn-primary cursor-pointer">
          {t("takePhoto", lang)}
          <input
            type="file"
            accept="image/*"
            capture="environment"
            className="sr-only"
            disabled={busy}
            onChange={(e) => void onPhoto(e)}
          />
        </label>
        <label className="btn btn-secondary cursor-pointer">
          {t("chooseFile", lang)}
          <input
            type="file"
            accept="application/pdf,image/png,image/jpeg,image/webp"
            className="sr-only"
            disabled={busy}
            onChange={(e) => void onFile(e)}
          />
        </label>
      </div>
      {pending && (
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => void send(pending, "photo")}
        >
          {t("sendAnyway", lang)}
        </button>
      )}
      <Announcer message={said} />
      {doc && (
        <article
          aria-labelledby="doc-title"
          className="space-y-3 rounded-2xl border-2 border-white/50 p-4"
        >
          <h2 id="doc-title" className="text-2xl font-black">
            {t("whatIFound", lang)}
          </h2>
          <p className="text-xl">{doc.explanation[lang]}</p>
          <ul className="space-y-2">
            {doc.facts.fields.map((f) => (
              <li key={f.name}>
                <button
                  type="button"
                  className="btn btn-secondary w-full text-left"
                  onClick={() => say(`${f.label[lang]}: ${f.spoken[lang]}. ${f.where[lang]}.`)}
                >
                  {f.label[lang]}: {f.value}
                  {f.unsure ? ` (${t("notSure", lang)})` : ""}
                </button>
              </li>
            ))}
          </ul>
          <RemindOffer kind="document" id={doc.document.id} />
        </article>
      )}
      <h2 className="text-2xl font-black">{t("recentDocuments", lang)}</h2>
      {list.data?.length === 0 && <p className="text-xl">{t("noDocuments", lang)}</p>}
      <ul className="space-y-3">
        {list.data?.map((d) => (
          <li key={d.id} className="flex flex-wrap items-center gap-3 text-xl">
            <span>
              {t(`doc_${d.doc_type}` as Key, lang)} ·{" "}
              {new Date(d.created_at).toLocaleDateString(lang === "ta" ? "ta-IN" : "en-IN")}
            </span>
            <button type="button" className="btn btn-secondary" onClick={() => void open(d.id)}>
              {t("hearAgain", lang)}
            </button>
            <button type="button" className="btn btn-secondary" onClick={() => void remove(d.id)}>
              {t("delete", lang)}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
