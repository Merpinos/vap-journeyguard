# The API for Render (Docker, free plan): the API and its worker in one service. The console runs on Vercel.
# Render builds this from the repository root (see render.yaml). To try it locally from the repo root:
#   docker build -f deploy/render/Dockerfile -t vap-api .
FROM python:3.13-slim

RUN useradd -m -u 1000 app
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY --chown=app backend backend
COPY --chown=app deploy/render deploy/render
RUN chmod +x deploy/render/start.sh

# Settings that are not secret. Keys, access codes and database passwords come from Render (render.yaml).
ENV PYTHONUNBUFFERED=1 \
    JG_ENV=demo \
    JG_SIMULATION_ENABLED=true \
    PUBLIC_DEPLOYMENT=true \
    OPENAI_CHAT_MODEL=gpt-6-luna \
    OPENAI_REASONING_EFFORT=none \
    OPENAI_EMBEDDING_MODEL=text-embedding-3-small \
    SMALLEST_VOICE_ID=chinmayi \
    SMALLEST_STT_LANGUAGE=hi

USER app
EXPOSE 10000
CMD ["/app/deploy/render/start.sh"]
