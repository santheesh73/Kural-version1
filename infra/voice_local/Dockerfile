# Optional self-hosted speech (compose profile "voice-local"). Large image; CPU by default.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git ffmpeg \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10002 --create-home voice
WORKDIR /srv
COPY infra/voice_local/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY infra/voice_local/server.py .
USER voice
# Models come from a mounted Hugging Face cache; no network at runtime.
ENV HF_HOME=/models HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
EXPOSE 8090
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8090"]
