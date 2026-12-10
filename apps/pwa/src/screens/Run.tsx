import { useEffect, useReducer } from "react";
import { Link, useParams } from "react-router-dom";
import type { RunEvent } from "../generated/contracts";
import { Announcer } from "../components/Announcer";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { PushToTalk, type Utterance } from "../components/PushToTalk";
import { RemindOffer } from "../components/RemindOffer";
import { ReportSkill } from "../components/ReportSkill";
import { SecretEntry } from "../components/SecretEntry";
import { askHelperForSecret, cancelRun, confirmStep, openEvents, submitSecret } from "../lib/api";
import { earcon } from "../lib/earcons";
import { t, type Lang } from "../lib/i18n";
import { useSettings } from "../lib/settings";
import { repeatLast, speak, stopSpeaking } from "../lib/speech";

export interface RunState {
  message: string;
  confirm: { stepId: string; readBack: string; expiresAt: string | null } | null;
  secret: { stepId: string; label: string } | null;
  captcha: { stepId: string; label: string; image: string | null; audio: string | null } | null;
  guardian: { expiresAt: string | null } | null;
  handoff: boolean;
  download: string | null;
  result: string | null;
  done: boolean;
}

export const initial: RunState = {
  message: "",
  confirm: null,
  secret: null,
  captcha: null,
  guardian: null,
  handoff: false,
  download: null,
  result: null,
  done: false,
};

type LocalAction =
  | { type: "local.secretSent" }
  | { type: "local.confirmDone"; message: string }
  | { type: "local.stopped" };
export type RunAction = RunEvent | LocalAction;

const GUARDIAN: Record<string, "guardianApproved" | "guardianDenied" | "guardianExpired"> = {
  approved: "guardianApproved",
  denied: "guardianDenied",
  expired: "guardianExpired",
};

/** Only a same-origin, signed API file path is ever used (never a URL from page content). */
function apiFile(u: unknown): string | null {
  return typeof u === "string" && u.startsWith("/files/") ? `/api${u}` : null;
}

export function reduce(lang: Lang) {
  return (s: RunState, e: RunAction): RunState => {
    switch (e.type) {
      case "local.secretSent":
        return { ...s, secret: null, captcha: null, message: t("working", lang) };
      case "local.confirmDone":
        return { ...s, confirm: null, message: e.message };
      case "local.stopped":
      case "run.cancelled":
        return {
          ...s,
          confirm: null,
          secret: null,
          captcha: null,
          guardian: null,
          done: true,
          message: t("stopped", lang),
        };
      case "run.started":
        return { ...s, message: t("working", lang) };
      case "progress.say":
        return { ...s, message: e.say?.[lang] ?? s.message };
      case "confirm.required":
        return {
          ...s,
          confirm: {
            stepId: e.step_id ?? "",
            readBack: e.read_back?.[lang] ?? "",
            expiresAt: e.expires_at ?? null,
          },
        };
      case "guardian.pending":
        // Arrives with the confirm question: don't talk over the read-back. "Waiting for
        // your helper" is said once the user has said yes (see answer()).
        return { ...s, guardian: { expiresAt: e.expires_at ?? null } };
      case "guardian.result":
        return {
          ...s,
          guardian: null,
          message: e.say?.[lang] ?? t(GUARDIAN[e.decision ?? "expired"] ?? "guardianExpired", lang),
        };
      case "secret.required":
        return { ...s, secret: { stepId: e.step_id ?? "", label: e.label?.[lang] ?? "" } };
      case "captcha.required":
        return {
          ...s,
          captcha: {
            stepId: e.step_id ?? "",
            label: e.label?.[lang] ?? "",
            image: apiFile(e.data?.image),
            audio: apiFile(e.data?.audio),
          },
          message: e.speak?.[lang] ?? t("handoff", lang),
        };
      case "handoff.required":
        return { ...s, handoff: true, message: e.speak?.[lang] ?? t("handoff", lang) };
      case "download.ready": {
        const url = apiFile(e.data?.url);
        return url ? { ...s, download: url } : s;
      }
      case "result.ready":
        return { ...s, result: e.speak?.[lang] ?? "", message: e.speak?.[lang] ?? "" };
      case "run.blocked":
        return {
          ...s,
          confirm: null,
          secret: null,
          captcha: null,
          guardian: null,
          done: true,
          message: e.speak?.[lang] ?? t("blocked", lang),
        };
      case "run.finished":
        return { ...s, guardian: null, done: true };
      default:
        return s;
    }
  };
}

/** Working → (Confirm | Secret | Guardian pending | Handoff) → Result. Every message is
 *  spoken and shown in the polite live region; "Stop" works at any point. */
export function Run() {
  const { runId = "" } = useParams();
  const { prefs } = useSettings();
  const lang = prefs.lang;
  const [state, dispatch] = useReducer(reduce(lang), initial);
  const voice = { server: prefs.serverVoice, spellOut: prefs.digitByDigit };

  useEffect(() => openEvents(runId, dispatch), [runId]);
  useEffect(() => {
    if (state.message) speak(state.message, lang, prefs.rate, voice);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.message]);
  useEffect(() => {
    if (state.confirm) {
      earcon("attention", prefs.sounds);
      speak(state.confirm.readBack, lang, prefs.rate, voice);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.confirm]);
  useEffect(() => {
    if (state.result) earcon("success", prefs.sounds);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.result]);

  const stop = async () => {
    stopSpeaking();
    dispatch({ type: "local.stopped" });
    await cancelRun(runId).catch(() => undefined);
  };
  const again = (slower: boolean, spellOut: boolean) =>
    repeatLast(slower ? Math.max(0.5, prefs.rate - 0.2) : prefs.rate, {
      ...voice,
      spellOut: spellOut || voice.spellOut,
    });

  const answer = async (u: string, spoken?: { confidence: number | null }) => {
    const r = await confirmStep(runId, state.confirm?.stepId ?? "", u, spoken);
    if (r.status === "ask_again") {
      if (r.say) speak(r.say[lang], lang, prefs.rate, voice);
      return; // keep the dialog open; only a clear yes/no closes it
    }
    // e.g. "waiting for your helper", or "you have no helper, so I did nothing".
    dispatch({ type: "local.confirmDone", message: r.say?.[lang] ?? t("working", lang) });
  };

  const heard = (u: Utterance) => {
    if (u.command === "stop") void stop();
    else if (u.command === "repeat") again(false, false);
    else if (u.command === "slower") again(true, false);
    else if (u.command === "spell_out") again(false, true);
    else if (state.confirm)
      void answer(u.text, u.spoken ? { confidence: u.confidence ?? null } : undefined);
  };

  return (
    <section aria-labelledby="run-title" className="space-y-6">
      <h1 id="run-title" className="text-3xl font-black">
        {state.result ? t("result", lang) : t("working", lang)}
      </h1>
      <Announcer message={state.message} />
      {state.result && <p className="text-3xl font-bold">{state.result}</p>}
      {state.result && <RemindOffer kind="run" id={runId} tries={6} />}
      {(state.result || state.handoff) && <ReportSkill runId={runId} />}
      {state.download && (
        <a className="btn btn-primary block text-center" href={state.download} download>
          {t("openFile", lang)}
        </a>
      )}
      {state.guardian && !state.confirm && <p className="text-2xl">{t("guardianWaiting", lang)}</p>}
      {state.handoff && <p className="text-2xl">{t("handoff", lang)}</p>}
      {state.captcha && (
        <div className="space-y-4">
          {state.captcha.image && (
            <img
              src={state.captcha.image}
              alt={t("captchaPicture", lang)}
              className="w-full max-w-md rounded-xl border-4 border-yellow-300 bg-white [image-rendering:pixelated]"
            />
          )}
          {state.captcha.audio && (
            <figure className="space-y-2">
              <figcaption className="text-2xl">{t("captchaAudio", lang)}</figcaption>
              {/* eslint-disable-next-line jsx-a11y/media-has-caption -- the site's audio puzzle: a transcript would be the answer; the picture and the helper are the alternatives */}
              <audio controls src={state.captcha.audio} className="w-full" />
            </figure>
          )}
          <SecretEntry
            title={t("captchaTitle", lang)}
            label={state.captcha.label}
            lang={lang}
            inputKind="text"
            visible
            onSubmit={async (v) => {
              const stepId = state.captcha?.stepId ?? "";
              dispatch({ type: "local.secretSent" });
              await submitSecret(runId, stepId, v);
            }}
          />
        </div>
      )}
      {state.secret && (
        <SecretEntry
          label={state.secret.label}
          lang={lang}
          onSubmit={async (v) => {
            const stepId = state.secret?.stepId ?? "";
            dispatch({ type: "local.secretSent" });
            await submitSecret(runId, stepId, v);
          }}
        />
      )}
      {(state.secret ?? state.captcha) && (
        <button
          type="button"
          className="btn btn-secondary w-full"
          onClick={() =>
            void askHelperForSecret(runId, (state.secret ?? state.captcha)?.stepId ?? "")
              .then((r) => r.say && dispatch({ type: "local.confirmDone", message: r.say[lang] }))
              .catch(() =>
                dispatch({ type: "local.confirmDone", message: t("connectionError", lang) }),
              )
          }
        >
          {t("askHelper", lang)}
        </button>
      )}
      <div className="grid grid-cols-3 gap-3">
        <button type="button" className="btn btn-secondary" onClick={() => again(false, false)}>
          {t("repeat", lang)}
        </button>
        <button type="button" className="btn btn-secondary" onClick={() => again(true, false)}>
          {t("slower", lang)}
        </button>
        <button type="button" className="btn btn-secondary" onClick={() => again(false, true)}>
          {t("spellOut", lang)}
        </button>
      </div>
      {!state.done ? (
        <button type="button" className="btn btn-danger w-full" onClick={() => void stop()}>
          {t("stop", lang)}
        </button>
      ) : (
        <Link to="/" className="btn btn-primary block text-center">
          {t("newRequest", lang)}
        </Link>
      )}
      {!state.done && !state.secret && !state.captcha && !state.confirm && (
        <PushToTalk lang={lang} onUtterance={heard} label={t("holdToTalk", lang)} />
      )}
      {state.confirm && (
        <ConfirmDialog
          readBack={state.confirm.readBack}
          lang={lang}
          expiresAt={state.confirm.expiresAt}
          onRepeat={() => again(false, false)}
          onAnswer={(u) => void answer(u)}
        >
          <PushToTalk lang={lang} onUtterance={heard} textFallback={false} />
        </ConfirmDialog>
      )}
    </section>
  );
}
