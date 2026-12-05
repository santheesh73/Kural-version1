import { useEffect, useReducer } from "react";
import { useParams } from "react-router-dom";
import type { RunEvent } from "../generated/contracts";
import { Announcer } from "../components/Announcer";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { SecretEntry } from "../components/SecretEntry";
import { confirmStep, openEvents, submitSecret } from "../lib/api";
import { t, type Lang } from "../lib/i18n";
import { useSettings } from "../lib/settings";
import { speak } from "../lib/speech";

export interface RunState {
  message: string;
  confirm: { stepId: string; readBack: string } | null;
  secret: { stepId: string; label: string } | null;
  result: string | null;
  done: boolean;
}

export const initial: RunState = {
  message: "",
  confirm: null,
  secret: null,
  result: null,
  done: false,
};

type LocalAction = { type: "local.secretSent" } | { type: "local.confirmDone"; message: string };
export type RunAction = RunEvent | LocalAction;

export function reduce(lang: Lang) {
  return (s: RunState, e: RunAction): RunState => {
    switch (e.type) {
      case "local.secretSent":
        return { ...s, secret: null, message: t("working", lang) };
      case "local.confirmDone":
        return { ...s, confirm: null, message: e.message };
      case "run.started":
        return { ...s, message: t("working", lang) };
      case "progress.say":
        return { ...s, message: e.say?.[lang] ?? s.message };
      case "confirm.required":
        return { ...s, confirm: { stepId: e.step_id ?? "", readBack: e.read_back?.[lang] ?? "" } };
      case "secret.required":
        return { ...s, secret: { stepId: e.step_id ?? "", label: e.label?.[lang] ?? "" } };
      case "result.ready":
        return { ...s, result: e.speak?.[lang] ?? "", message: e.speak?.[lang] ?? "" };
      case "run.blocked":
        return { ...s, confirm: null, secret: null, done: true, message: t("blocked", lang) };
      case "run.finished":
        return { ...s, done: true };
      default:
        return s;
    }
  };
}

export function Run() {
  const { runId = "" } = useParams();
  const { prefs } = useSettings();
  const [state, dispatch] = useReducer(reduce(prefs.lang), initial);

  useEffect(() => openEvents(runId, dispatch), [runId]);
  useEffect(() => {
    if (state.message) speak(state.message, prefs.lang, prefs.rate);
  }, [state.message, prefs.lang, prefs.rate]);
  useEffect(() => {
    if (state.confirm) speak(state.confirm.readBack, prefs.lang, prefs.rate);
  }, [state.confirm, prefs.lang, prefs.rate]);

  return (
    <section aria-labelledby="run-title" className="space-y-6">
      <h1 id="run-title" className="text-3xl font-black">
        {state.result ? t("result", prefs.lang) : t("working", prefs.lang)}
      </h1>
      <Announcer message={state.message} />
      {state.result && <p className="text-3xl font-bold">{state.result}</p>}
      {state.secret && (
        <SecretEntry
          label={state.secret.label}
          lang={prefs.lang}
          onSubmit={async (v) => {
            const stepId = state.secret?.stepId ?? "";
            dispatch({ type: "local.secretSent" });
            await submitSecret(runId, stepId, v);
          }}
        />
      )}
      {state.confirm && (
        <ConfirmDialog
          readBack={state.confirm.readBack}
          lang={prefs.lang}
          onAnswer={async (u) => {
            const r = await confirmStep(runId, state.confirm?.stepId ?? "", u);
            if (r.status === "ask_again") {
              if (r.say) speak(r.say[prefs.lang], prefs.lang, prefs.rate);
              return; // keep the dialog open; only a clear yes/no closes it
            }
            dispatch({ type: "local.confirmDone", message: t("working", prefs.lang) });
          }}
        />
      )}
    </section>
  );
}
