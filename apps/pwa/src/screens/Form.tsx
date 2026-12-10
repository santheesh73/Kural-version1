import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Announcer } from "../components/Announcer";
import { PushToTalk, type Utterance } from "../components/PushToTalk";
import {
  answerForm,
  discardForm,
  formAttach,
  formBack,
  formChange,
  formSkip,
  getForm,
  HttpError,
  listForms,
  sayToForm,
  submitForm,
  type FormView,
} from "../lib/api";
import { earcon } from "../lib/earcons";
import { fileToBase64 } from "../lib/files";
import { t } from "../lib/i18n";
import { useSettings } from "../lib/settings";
import { repeatLast, speak } from "../lib/speech";

/** The form copilot: one question per screen ("Question 3 of 10"), then a review of
 *  every answer by section. Answers are checked on the server by the signed skill's
 *  own rules. "Fill in the form" only starts the run: nothing is sent to the site
 *  until Kural reads the whole form back and you (and your helper) say yes. */
export function Form() {
  const { id = "" } = useParams();
  const { prefs } = useSettings();
  const lang = prefs.lang;
  const nav = useNavigate();
  const loaded = useQuery({ queryKey: ["form", id], queryFn: () => getForm(id), gcTime: 0 });
  const [view, setView] = useState<FormView | null>(null);
  const [value, setValue] = useState("");
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const voice = { server: prefs.serverVoice, spellOut: prefs.digitByDigit };

  function say(text: string) {
    setSaid(text);
    speak(text, lang, prefs.rate, voice);
  }

  function show(v: FormView) {
    setView(v);
    setValue("");
    if (v.event === "retry") earcon("error", prefs.sounds);
    if (v.say) say(v.say[lang]);
    // Each question is a new "screen": move focus to its heading for screen readers.
    requestAnimationFrame(() => heading.current?.focus());
  }

  useEffect(() => {
    if (loaded.data) show(loaded.data);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loaded.data]);

  async function act(fn: () => Promise<FormView>) {
    setBusy(true);
    try {
      show(await fn());
    } catch (e) {
      earcon("error", prefs.sounds);
      if (e instanceof HttpError && e.status === 422) say(t("formFileRefused", lang));
      else if (e instanceof HttpError && (e.status === 404 || e.status === 409))
        say(t("formGone", lang));
      else say(t("connectionError", lang));
    } finally {
      setBusy(false);
    }
  }

  async function onVoice(u: Utterance) {
    if (u.command === "repeat" || u.command === "slower") {
      repeatLast(u.command === "slower" ? Math.max(0.5, prefs.rate - 0.2) : prefs.rate, voice);
      return;
    }
    await act(() => sayToForm(id, u.text));
  }

  async function onFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (file) await act(async () => formAttach(id, await fileToBase64(file)));
  }

  async function fill() {
    setBusy(true);
    try {
      const r = await submitForm(id);
      nav(`/run/${r.run_id}`);
    } catch (e) {
      earcon("error", prefs.sounds);
      if (e instanceof HttpError && e.status === 409) {
        // An answer (often an expired attachment) is asked for again.
        const v = await getForm(id);
        show(v);
        say(`${t("formAgain", lang)} ${v.say?.[lang] ?? ""}`);
      } else say(t("connectionError", lang));
    } finally {
      setBusy(false);
    }
  }

  async function discard() {
    await discardForm(id);
    say(t("formDiscarded", lang));
    nav("/forms");
  }

  function submitAnswer(e: FormEvent) {
    e.preventDefault();
    if (value.trim()) void act(() => answerForm(id, value));
  }

  if (loaded.isError) return <p className="text-xl">{t("formGone", lang)}</p>;
  if (!view) return <p className="text-xl">{t("working", lang)}</p>;
  const field = view.fields.find((f) => f.name === view.current);
  const open = view.status === "open";
  const position = field ? view.fields.indexOf(field) + 1 : view.total;

  return (
    <section aria-labelledby="form-title" className="space-y-6">
      <h1 id="form-title" className="text-3xl font-black">
        {view.title[lang]}
      </h1>
      <progress
        className="w-full"
        max={view.total}
        value={view.answered}
        aria-label={`${view.answered} / ${view.total} ${t("formAnswered", lang)}`}
      />
      {!open && <p className="text-xl">{t("formGone", lang)}</p>}
      {open && view.mode === "asking" && field && (
        <div className="space-y-4">
          <h2 ref={heading} tabIndex={-1} className="text-2xl font-black">
            {t("formQuestion", lang)} {position} {t("formOf", lang)} {view.total}:{" "}
            {field.label[lang]}
          </h2>
          <p className="text-xl">{field.ask[lang]}</p>
          {field.type === "file" ? (
            <div className="flex flex-wrap gap-4">
              <label className="btn btn-primary cursor-pointer">
                {t("formTakePhoto", lang)}
                <input
                  type="file"
                  accept="image/*"
                  capture="environment"
                  className="sr-only"
                  disabled={busy}
                  onChange={(e) => void onFile(e)}
                />
              </label>
              <label className="btn btn-secondary cursor-pointer">
                {t("formAttach", lang)}
                <input
                  type="file"
                  accept="application/pdf,image/png,image/jpeg"
                  className="sr-only"
                  disabled={busy}
                  onChange={(e) => void onFile(e)}
                />
              </label>
            </div>
          ) : field.choices ? (
            <div role="group" aria-label={field.label[lang]} className="grid gap-3">
              {field.choices.map((c) => (
                <button
                  key={c}
                  type="button"
                  className="btn btn-secondary"
                  disabled={busy}
                  onClick={() => void act(() => answerForm(id, c))}
                >
                  {c}
                </button>
              ))}
            </div>
          ) : (
            <form onSubmit={submitAnswer} className="space-y-3">
              <label htmlFor="form-answer" className="block text-xl">
                {field.label[lang]}
              </label>
              <input
                id="form-answer"
                className="w-full rounded-xl border-2 p-3 text-2xl text-black"
                inputMode={field.type === "digits" ? "numeric" : "text"}
                autoComplete="off"
                value={value}
                onChange={(e) => setValue(e.target.value)}
              />
              <button type="submit" className="btn btn-primary" disabled={busy}>
                {t("formNext", lang)}
              </button>
            </form>
          )}
          <PushToTalk lang={lang} onUtterance={(u) => void onVoice(u)} onVoiceProblem={say} />
          <div className="flex flex-wrap gap-4">
            <button
              type="button"
              className="btn btn-secondary"
              disabled={busy}
              onClick={() => void act(() => formBack(id))}
            >
              {t("formBack", lang)}
            </button>
            {field.optional && (
              <button
                type="button"
                className="btn btn-secondary"
                disabled={busy}
                onClick={() => void act(() => formSkip(id))}
              >
                {t("formSkip", lang)}
              </button>
            )}
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => {
                say(t("formSaved", lang));
                nav("/forms");
              }}
            >
              {t("formSaveExit", lang)}
            </button>
          </div>
        </div>
      )}
      {open && view.mode === "review" && (
        <div className="space-y-6">
          <h2 ref={heading} tabIndex={-1} className="text-2xl font-black">
            {t("formReview", lang)}
          </h2>
          {view.sections.map((sec) => (
            <section key={sec.id} aria-labelledby={`sec-${sec.id}`} className="space-y-2">
              <h3 id={`sec-${sec.id}`} className="text-xl font-black">
                {sec.title[lang]}
              </h3>
              <dl className="space-y-2">
                {view.fields
                  .filter((f) => f.section === sec.id)
                  .map((f) => (
                    <div key={f.name} className="flex flex-wrap items-center gap-3 text-xl">
                      <dt className="font-bold">{f.label[lang]}:</dt>
                      <dd>{f.value_masked || t("formNotAnswered", lang)}</dd>
                      <dd>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          aria-label={`${t("formChange", lang)}: ${f.label[lang]}`}
                          disabled={busy}
                          onClick={() => void act(() => formChange(id, f.name))}
                        >
                          {t("formChange", lang)}
                        </button>
                      </dd>
                    </div>
                  ))}
              </dl>
            </section>
          ))}
          <p className="text-xl">{t("formFillNote", lang)}</p>
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy}
            onClick={() => void fill()}
          >
            {t("formFill", lang)}
          </button>
        </div>
      )}
      {open && (
        <button type="button" className="btn btn-secondary" onClick={() => void discard()}>
          {t("formDiscard", lang)}
        </button>
      )}
      <Announcer message={said} />
    </section>
  );
}

/** Saved applications: carry on where you stopped (on any channel). */
export function Forms() {
  const { prefs } = useSettings();
  const lang = prefs.lang;
  const nav = useNavigate();
  const list = useQuery({ queryKey: ["forms"], queryFn: listForms, gcTime: 0 });
  return (
    <section aria-labelledby="forms-title" className="space-y-6">
      <h1 id="forms-title" className="text-3xl font-black">
        {t("forms", lang)}
      </h1>
      <p className="text-xl">{t("formsIntro", lang)}</p>
      {list.data?.length === 0 && <p className="text-xl">{t("formsNone", lang)}</p>}
      <ul className="space-y-3">
        {list.data?.map((d) => (
          <li key={d.id} className="flex flex-wrap items-center gap-3 text-xl">
            <span>
              {d.title[lang]} · {d.answered}/{d.total} {t("formAnswered", lang)}
            </span>
            <button type="button" className="btn btn-primary" onClick={() => nav(`/form/${d.id}`)}>
              {t("formContinue", lang)}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
