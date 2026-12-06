"""Offline stand-ins for the live skills' sites, built from skills/live/fixtures/.

Served under /fixtures/<skill>/… on the practice site so integration tests can run each
live skill end to end (including its CAPTCHA handoff) without touching a real government
or university server. Only fake data; the CAPTCHA answer is a fixed test value that a
*test* supplies through the secret channel, exactly as a person would.
"""

from __future__ import annotations

import html
import io
import struct
import wave
import zlib
from pathlib import Path

from fastapi import APIRouter, Form
from fastapi.responses import HTMLResponse, Response

ROOT = Path(__file__).resolve().parents[1] / "skills" / "live" / "fixtures"
CAPTCHA_ANSWER = "K7R2Q"  # what the (fake) picture "says"; tests type it like a human

# Fake accounts (same fake numbers as the rest of the practice site).
BILLS = {("123456789012", "9876543210"): ("1,234.50", "15/12/2026")}
RESULTS = {"REG1234567": "PASS (CGPA 8.21)"}
STUDENTS = {"STU2024001": ("correct horse battery", "86.5")}

router = APIRouter(prefix="/fixtures")


def _page(rel: str, **fill: str) -> HTMLResponse:
    text = (ROOT / rel).read_text(encoding="utf-8")
    for k, v in fill.items():
        text = text.replace("{{" + k + "}}", html.escape(v))
    return HTMLResponse(text)


def _png(w: int = 160, h: int = 50) -> bytes:
    """A plain striped PNG (stands in for a CAPTCHA picture; nothing to read in it)."""
    rows = b"".join(
        b"\x00" + bytes((200 if (x // 8 + y // 8) % 2 else 90) for x in range(w * 3))
        for y in range(h)
    )

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    body = chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")
    return b"\x89PNG\r\n\x1a\n" + body


def _wav() -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(1)
        w.setframerate(8000)
        w.writeframes(bytes(128 + (40 if (i // 20) % 2 else -40) for i in range(4000)))
    return buf.getvalue()


PNG = _png()
WAV = _wav()


# ---- tnpdcl_bill_status (form = sanitised real snapshot; result = synthetic) -------------
_TN = "/tnpdcl/BillStatus"
_TN_MSG = '<div id="messages" class="ui-messages ui-widget" aria-live="polite"></div>'


@router.get(f"{_TN}/billstatus.xhtml", response_class=HTMLResponse)
def tn_form() -> HTMLResponse:
    return _page("tnpdcl_bill_status/form.html")


@router.get(f"{_TN}/captcha.jpg")
def tn_captcha() -> Response:
    return Response(PNG, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.post(f"{_TN}/billstatus.xhtml", response_class=HTMLResponse)
def tn_lookup(serviceno: str = Form(""), mob: str = Form(""), cap: str = Form("")) -> HTMLResponse:
    if cap.strip().upper() != CAPTCHA_ANSWER:
        return _tn_error("Invalid Captcha")
    bill = BILLS.get((serviceno.strip(), mob.strip()))
    if bill is None:
        return _tn_error("Service connection number and mobile number do not match")
    return _page("tnpdcl_bill_status/result.html", AMOUNT=bill[0], DUE=bill[1])


def _tn_error(msg: str) -> HTMLResponse:
    text = (ROOT / "tnpdcl_bill_status/form.html").read_text(encoding="utf-8")
    shown = _TN_MSG.replace("></div>", f">{html.escape(msg)}</div>")
    return HTMLResponse(text.replace(_TN_MSG, shown))


# ---- university_result (synthetic) ------------------------------------------------------
@router.get("/university_result/results", response_class=HTMLResponse)
def uni_form() -> HTMLResponse:
    return _page("university_result/results.html", ERROR="")


@router.get("/university_result/captcha.png")
def uni_captcha() -> Response:
    return Response(PNG, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.get("/university_result/captcha.wav")
def uni_audio() -> Response:
    return Response(WAV, media_type="audio/wav", headers={"Cache-Control": "no-store"})


@router.post("/university_result/results", response_class=HTMLResponse)
def uni_lookup(reg: str = Form(""), cap: str = Form("")) -> HTMLResponse:
    if cap.strip().upper() != CAPTCHA_ANSWER:
        return _page("university_result/results.html", ERROR="Invalid captcha, please try again")
    result = RESULTS.get(reg.strip().upper())
    if result is None:
        return _page("university_result/results.html", ERROR="No result for this register number")
    return _page("university_result/result.html", RESULT=result)


# ---- college_attendance (synthetic) ----------------------------------------------------
@router.get("/college_attendance/login", response_class=HTMLResponse)
def college_login() -> HTMLResponse:
    return _page("college_attendance/login.html", ERROR="")


@router.post("/college_attendance/login", response_class=HTMLResponse)
def college_sign_in(sid: str = Form(""), pw: str = Form("")) -> HTMLResponse:
    student = STUDENTS.get(sid.strip().upper())
    if student is None or pw != student[0]:
        return _page("college_attendance/login.html", ERROR="Wrong student ID or password")
    return _page("college_attendance/dashboard.html", ATTENDANCE=student[1])
