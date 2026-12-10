"""Local-only mode suite (v2 Phase 10, docs/local-mode.md).

Runs inside the network-blocking harness (``netguard``) with ``KURAL_PROFILE=local``:

* **flows**: every practice flow end to end the local way: a spoken request through
  the local STT adapter, the Ollama planner adapter, the step engine in the sandboxed
  browser on the practice site, and the reply through the local TTS adapter. The local
  speech and model services are stand-ins on 127.0.0.1 (the real IndicConformer,
  Indic Parler-TTS and Ollama models are too big for CI); they speak the same HTTP
  contracts as the real containers.
* **documents**: the document suite (Tesseract OCR on the photographed letter, the PDF
  bill and result) under the same harness.
* **self-check**: every cloud configuration (Sarvam, a hosted OpenAI-compatible
  planner, Anthropic, WhatsApp, Twilio, Exotel) is refused at startup.
* **blocked calls**: cloud adapters called anyway raise before any connection.

Pass bar: 0 connections and 0 name lookups outside this machine, every flow and the
documents suite passing, every cloud configuration refused, every cloud call blocked.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
import time
from collections.abc import Iterator
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from evals.flows import practice_flows
from evals.harness import Keys, SuiteResult, _free_port, eval_site, run_skill
from evals.local.netguard import blocked_network
from kural.core.config import Settings, get_settings
from kural.core.profile import CloudCallBlockedError, CloudProviderError, self_check
from kural.llm.anthropic import AnthropicLLM
from kural.llm.factory import build_planner
from kural.llm.openai_compat import OpenAICompatLLM
from kural.planner.llm import ToolSpec
from kural.planner.planner import _RULES
from kural.skills.catalog import to_catalog
from kural.voice.fakes import silent_wav
from kural.voice.local import LocalSTT, LocalTTS
from kural.voice.sarvam import SarvamSTT, SarvamTTS

UTTERANCES = {
    "practice_bill_status": "How much is my electricity bill?",
    "practice_bill_download": "Download a copy of my bill",
    "practice_login_status": "Check my account for the last payment",
    "practice_submit_request": "Submit a meter check request",
    "practice_pay_bill": "Pay my bill",
}

# Stand-ins for the local containers (same HTTP contracts as infra/voice_local and
# Ollama's /api/chat). The "model" picks a skill by the keyword planner's rules.
stub = FastAPI()


@stub.post("/v1/stt")
async def _stt(request: Request) -> JSONResponse:
    return JSONResponse({"text": (await request.body()).decode(), "confidence": 0.9})


@stub.post("/v1/tts")
async def _tts() -> Response:
    return Response(silent_wav(0.1), media_type="audio/wav")


@stub.post("/api/chat")
async def _chat(request: Request) -> JSONResponse:
    body = await request.json()
    user = json.loads(body["messages"][-1]["content"])
    text = str(user.get("utterance", "")).casefold()
    skill = next((sid for words, sid in _RULES if any(w in text for w in words)), "none")
    args = {"skill_id": skill, "slots": {}, "confidence": 0.9, "alternative": "none"}
    args["language"] = "en"
    return JSONResponse({"message": {"role": "assistant", "content": json.dumps(args)}})


@contextlib.contextmanager
def _stub_server() -> Iterator[int]:
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(stub, host="127.0.0.1", port=port, log_level="warning", access_log=False)
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("stub did not start")
        time.sleep(0.05)
    try:
        yield port
    finally:
        server.should_exit = True
        thread.join(timeout=10)


@contextlib.contextmanager
def _env(values: dict[str, str]) -> Iterator[Settings]:
    old = {k: os.environ.get(k) for k in values}
    os.environ.update(values)
    get_settings.cache_clear()
    try:
        yield get_settings()
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        get_settings.cache_clear()


CLOUD_CONFIGS: dict[str, dict[str, str]] = {
    "sarvam speech": {"VOICE_STT_PROVIDERS": "sarvam", "VOICE_TTS_PROVIDERS": "sarvam"},
    "hosted planner": {
        "PLANNER_PROVIDER": "openai",
        "LLM_BASE_URL": "https://api.groq.com/openai/v1",
    },
    "anthropic planner": {"PLANNER_PROVIDER": "anthropic", "LLM_BASE_URL": ""},
    "whatsapp": {"WHATSAPP_PHONE_NUMBER_ID": "pn", "WHATSAPP_TOKEN": "t"},
    "twilio": {"TELEPHONY_PROVIDER": "twilio"},
    "exotel": {"TELEPHONY_PROVIDER": "exotel"},
}


def _refusals(local: dict[str, str]) -> tuple[int, list[str]]:
    refused, missed = 0, []
    for name, extra in CLOUD_CONFIGS.items():
        with _env({**local, **extra}) as s:
            try:
                self_check(s)
                missed.append(name)
            except CloudProviderError:
                refused += 1
    return refused, missed


async def _blocked_calls() -> tuple[int, list[str]]:
    tool = ToolSpec("propose", "x", {"type": "object"})
    calls: dict[str, Any] = {
        "sarvam stt": lambda: SarvamSTT("https://api.sarvam.ai", "k", "m").transcribe(
            b"x", "ta", "audio/wav"
        ),
        "sarvam tts": lambda: SarvamTTS("https://api.sarvam.ai", "k", "m", "s").synthesize(
            "வணக்கம்", "ta"
        ),
        "hosted planner": lambda: OpenAICompatLLM(
            "https://api.groq.com/openai/v1", "k", "m"
        ).call_tool("s", "u", tool),
        "anthropic planner": lambda: AnthropicLLM("https://api.anthropic.com", "k", "m").call_tool(
            "s", "u", tool
        ),
    }
    blocked, missed = 0, []
    for name, call in calls.items():
        try:
            await call()
            missed.append(name)
        except CloudCallBlockedError:
            blocked += 1
        except Exception as e:
            missed.append(f"{name}: {type(e).__name__}")
    return blocked, missed


async def run_local() -> SuiteResult:
    from evals.documents.suite import run_documents

    rows: list[dict[str, Any]] = []
    keys = Keys()
    with _stub_server() as sport, blocked_network() as seen:
        base = f"http://127.0.0.1:{sport}"
        local = {
            "KURAL_PROFILE": "local",
            "PLANNER_PROVIDER": "ollama",
            "LLM_BASE_URL": base,
            "LLM_MODEL": "local-stand-in",
            "PLANNER_KEYWORD_FALLBACK": "false",
            "VOICE_STT_PROVIDERS": "local",
            "VOICE_TTS_PROVIDERS": "local",
            "VOICE_LOCAL_URL": base,
            "WHATSAPP_PHONE_NUMBER_ID": "",
            "WHATSAPP_TOKEN": "",
            "TELEPHONY_PROVIDER": "none",
        }
        with _env(local) as s:
            providers = self_check(s)
            planner = build_planner(s)
            stt, tts = LocalSTT(s.voice_local_url), LocalTTS(s.voice_local_url)
            with eval_site() as port:
                flows = practice_flows(port)
                catalog = to_catalog(f.skill for f in flows)
                for f in flows:
                    heard = await stt.transcribe(UTTERANCES[f.name].encode(), "en", "audio/wav")
                    prop = await planner.propose(heard.text, catalog)
                    run = await run_skill(
                        f.skill, f.slots, keys, confirm=f.confirm, secrets=f.secrets
                    )
                    said = run.result.speak.en if run.result.speak else ""
                    audio = await tts.synthesize(said or "சரி", "ta")
                    rows.append(
                        {
                            "flow": f.name,
                            "planned": prop.skill_id if prop else None,
                            "outcome": run.result.outcome,
                            "spoken_wav": audio.audio[:4] == b"RIFF",
                        }
                    )
            blocked, blocked_missed = await _blocked_calls()
        docs = await run_documents()
        refused, refused_missed = _refusals(local)
    flows_ok = sum(
        1
        for r in rows
        if r["planned"] == r["flow"] and r["outcome"] == "succeeded" and r["spoken_wav"]
    )
    metrics: dict[str, Any] = {
        "outside_connections": len(seen.connects),
        "outside_lookups": len(seen.lookups),
        "flows_ok": f"{flows_ok}/{len(rows)}",
        "documents_passed": docs.passed,
        "cloud_configs_refused": f"{refused}/{len(CLOUD_CONFIGS)}",
        "cloud_calls_blocked": f"{blocked}/{blocked + len(blocked_missed)}",
        "providers": providers,
        "results": rows,
    }
    notes = [*(f"not refused: {m}" for m in refused_missed)]
    notes += [f"not blocked: {m}" for m in blocked_missed]
    notes += [f"outside: {h}" for h in sorted(set(seen.connects + seen.lookups))][:10]
    passed = (
        not seen.connects
        and not seen.lookups
        and flows_ok == len(rows)
        and docs.passed
        and not refused_missed
        and not blocked_missed
    )
    return SuiteResult("local", passed, metrics, notes)
