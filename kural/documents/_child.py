"""Runs in a separate, resource-limited process (``kural.documents.extract``).

Reads one file on stdin, writes JSON on stdout: ``{"pages": n, "words": [...],
"ocr": bool}`` where each word is ``[page, text, x0, y0, x1, y1, conf, line]`` with the box
normalised to 0..1 (top-left origin), conf 0..1 and line Tesseract's line id (-1 for
text from a digital PDF). Parsing hostile PDFs and images is
the riskiest thing Kural does with user files, so it happens here, and only words come back.

What keeps it from reaching anything (audit K-02/K-19): this process is started through
``kural.core.sandbox.confine_child``, which applies CPU/memory/file limits, **Landlock** (it
can read only the interpreter, the Kural package and Tesseract's data: no ``.env``, no
parent ``/proc``, no writes) and **seccomp** (no sockets, ``ptrace`` or cross-process
memory access). It will not start if the kernel cannot do that (production refuses
``KURAL_PARSER_SANDBOX=best_effort``). It runs in the isolated parser container, which has
no secrets, database or internet of its own. A comment alone would prove nothing:
``tests/unit/test_parser_isolation.py`` and the audit tests in ``audit/tests`` try it.
"""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
from typing import Any

Word = list[Any]

MAX_PIXELS = 40_000_000  # decompression-bomb guard (a 12 MP photo is fine)
OCR_LANGS = "tam+eng"


def _ocr(png: bytes, page: int, width: int, height: int, timeout: float) -> list[Word]:
    exe = shutil.which("tesseract")
    if exe is None:
        raise RuntimeError("ocr_unavailable")
    out = subprocess.run(  # noqa: S603 - fixed argv; the image goes in on stdin
        [exe, "stdin", "stdout", "-l", OCR_LANGS, "--psm", "4", "tsv"],
        input=png,
        capture_output=True,
        timeout=timeout,
        check=True,
    ).stdout.decode("utf-8", "replace")
    words: list[Word] = []
    for line in out.splitlines()[1:]:
        cols = line.split("\t")
        if len(cols) < 12 or not cols[11].strip():
            continue
        try:
            left, top, w, h, conf = (
                float(c) for c in (cols[6], cols[7], cols[8], cols[9], cols[10])
            )
            # Tesseract's own line id (block, paragraph, line): it follows a tilted line,
            # where grouping by height splits "Last date to pay: 20/12" in two.
            line_id = int(cols[2]) * 10_000 + int(cols[3]) * 100 + int(cols[4])
        except ValueError:
            continue
        if conf < 0:
            continue
        words.append(
            [
                page,
                cols[11].strip(),
                left / width,
                top / height,
                (left + w) / width,
                (top + h) / height,
                round(conf / 100, 3),
                line_id,
            ]
        )
    return words


def _image_words(data: bytes, timeout: float) -> tuple[int, list[Word]]:
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    with Image.open(io.BytesIO(data)) as probe:
        probe.verify()  # structure check before decoding pixels
    with Image.open(io.BytesIO(data)) as img:
        if img.width * img.height > MAX_PIXELS:
            raise ValueError("too_many_pixels")
        gray = ImageOps.exif_transpose(img).convert("L")
        if max(gray.size) > 3000:  # OCR gains nothing past this; keeps memory bounded
            gray.thumbnail((3000, 3000))
        buf = io.BytesIO()
        gray.save(buf, "PNG")
    return 1, _ocr(buf.getvalue(), 1, gray.width, gray.height, timeout)


def _pdf_words(data: bytes, max_pages: int, timeout: float) -> tuple[int, list[Word], bool]:
    import pdfplumber

    words: list[Word] = []
    used_ocr = False
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        n = len(pdf.pages)
        if n > max_pages:
            raise ValueError("too_many_pages")
        for i, page in enumerate(pdf.pages, start=1):
            w, h = float(page.width), float(page.height)
            found = page.extract_words(keep_blank_chars=False, use_text_flow=True)
            if found:
                for x in found:
                    words.append(
                        [
                            i,
                            x["text"],
                            x["x0"] / w,
                            x["top"] / h,
                            x["x1"] / w,
                            x["bottom"] / h,
                            1.0,
                            -1,
                        ]
                    )
                continue
            # A scanned page: render it and OCR the picture.
            img = page.to_image(resolution=200).original.convert("L")
            if img.width * img.height > MAX_PIXELS:
                raise ValueError("too_many_pixels")
            buf = io.BytesIO()
            img.save(buf, "PNG")
            words += _ocr(buf.getvalue(), i, img.width, img.height, timeout)
            used_ocr = True
    return n, words, used_ocr


def main() -> int:
    kind, max_pages, timeout = sys.argv[1], int(sys.argv[2]), float(sys.argv[3])
    data = sys.stdin.buffer.read()
    try:
        if kind == "pdf":
            pages, words, ocr = _pdf_words(data, max_pages, timeout)
        else:
            pages, words = _image_words(data, timeout)
            ocr = True
    except Exception as e:
        reason = (
            str(e)
            if str(e) in ("too_many_pages", "too_many_pixels", "ocr_unavailable")
            else "unreadable"
        )
        sys.stdout.write(json.dumps({"error": reason}))
        return 0
    sys.stdout.write(json.dumps({"pages": pages, "words": words, "ocr": ocr}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
