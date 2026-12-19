# Shared image for api / worker / practice_site. Non-root, no build tools at runtime.
# axe-core (accessibility reports, docs/a11y-reports.md), pinned to the version in the
# pnpm lockfile and fetched at build time only; the running worker has no internet.
FROM node:22-slim AS axe
RUN npm install --no-save --ignore-scripts --prefix /axe axe-core@4.14.1

FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy \
    PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY kural ./kural
COPY practice_site ./practice_site
COPY scripts ./scripts
COPY alembic.ini ./
RUN uv sync --frozen --no-dev && useradd --uid 10001 --create-home kural \
    # Published audit-log heads (K-07): the maintenance container writes here, the API reads;
    # a named volume mounted over this path takes this ownership on first use.
    && mkdir -p /var/lib/kural/anchors && chown 10001:10001 /var/lib/kural/anchors
ENV PATH="/app/.venv/bin:$PATH"

FROM base AS api
# ffmpeg: WhatsApp voice notes (OGG/Opus <-> WAV), run sandboxed with rlimits and a
# timeout (kural/channels/whatsapp/media.py). Media is decoded in memory, never stored.
# Documents are NOT parsed here (audit K-02): no PDF/OCR tooling in the image that holds the
# Guard key; they go to the `parser` image below.
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
USER kural
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/healthz')"
CMD ["uvicorn", "--factory", "kural.api.app:create_app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]

FROM base AS parser
# The isolated document parser (kural/documents/parser_app.py): hostile PDFs and photos are
# parsed here, in a container that holds none of Kural's secrets, has no database or Redis
# on its network and no way out. tesseract (Tamil + English) does the OCR, inside the
# kernel-confined child (kural/core/sandbox.py).
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr tesseract-ocr-tam tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*
USER kural
EXPOSE 9000
HEALTHCHECK CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:9000/healthz')"
CMD ["uvicorn", "--factory", "kural.documents.parser_app:create_app", "--host", "0.0.0.0", "--port", "9000"]

FROM base AS worker
# Chromium + its OS deps installed at build time; the running container has no internet.
# libatomic1: needed by Playwright's bundled node driver on slim images.
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && playwright install --with-deps chromium && chmod -R a+rX /opt/pw-browsers \
    && rm -rf /var/lib/apt/lists/*
COPY --from=axe /axe/node_modules/axe-core/axe.min.js /opt/axe/axe.min.js
ENV AXE_JS_PATH=/opt/axe/axe.min.js
USER kural
CMD ["celery", "-A", "kural.executor.tasks", "worker", "--loglevel=INFO", "--concurrency=1"]

FROM base AS practice_site
# Offline stand-ins for the live skills' sites (no real data; see the README there).
COPY skills/live/fixtures ./skills/live/fixtures
USER kural
EXPOSE 8081
CMD ["uvicorn", "practice_site.app:app", "--host", "0.0.0.0", "--port", "8081"]
