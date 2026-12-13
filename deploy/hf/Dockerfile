# syntax=docker/dockerfile:1
#
# VAP JourneyGuard in one container for a Hugging Face Space (Docker SDK): Postgres, Redis, the API, the worker,
# the console and nginx in front on port 7860, the only public port.
#
# The Space holds just this file and its README. The code is pulled from the private GitHub repo at build time
# with a read-only token (Space secret GITHUB_TOKEN), so it never becomes public. To deploy newer code, push to
# the branch and change CODE_REV below (or use "Factory rebuild" in the Space settings).
#
# Test on your own machine from the repo root:
#   docker build --build-arg SRC=local -f deploy/hf/Dockerfile -t vap-space .

ARG SRC=git

FROM alpine/git:latest AS src-git
ARG REPO=github.com/Merpinos/vap-journeyguard.git
ARG REF=deploy/cloud
ARG CODE_REV=1
RUN --mount=type=secret,id=GITHUB_TOKEN,mode=0444,required=true \
    echo "code revision ${CODE_REV}" \
    && git clone --quiet --depth 1 --branch "${REF}" \
       "https://x-access-token:$(cat /run/secrets/GITHUB_TOKEN)@${REPO}" /src \
    && rm -rf /src/.git

FROM scratch AS src-local
COPY . /src

FROM src-${SRC} AS src

# ---- console: a production build that talks to the API on its own address
FROM node:22-slim AS console
WORKDIR /app/frontend
COPY --from=src /src/frontend/package.json /src/frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY --from=src /src/frontend/ ./
ENV NEXT_TELEMETRY_DISABLED=1 \
    NEXT_PUBLIC_API_BASE=/api/jg/v1 \
    NEXT_PUBLIC_WS_BASE=same-origin
RUN npm run build

# ---- runtime
FROM python:3.13-slim-trixie
RUN mkdir -p /etc/postgresql-common/createcluster.d \
    && echo "create_main_cluster = false" > /etc/postgresql-common/createcluster.d/no-main-cluster.conf \
    && apt-get update \
    && apt-get install -y --no-install-recommends postgresql redis-server nginx libstdc++6 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=node:22-slim /usr/local/bin/node /usr/local/bin/node

RUN useradd -m -u 1000 user
WORKDIR /app
COPY --from=src --chown=user /src/backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY --from=src --chown=user /src/backend backend
COPY --from=src --chown=user /src/infra infra
COPY --from=src --chown=user /src/deploy/hf deploy/hf
COPY --from=console --chown=user /app/frontend frontend
RUN chmod +x deploy/hf/start.sh

# Settings that are not secret. Keys and access codes come from the Space secrets (see deploy/hf/README.md).
ENV PYTHONUNBUFFERED=1 \
    JG_ENV=demo \
    JG_SIMULATION_ENABLED=true \
    ADMIN_DATABASE_URL=postgresql+asyncpg://postgres@127.0.0.1:5432/hospital \
    DATABASE_URL=postgresql+asyncpg://jg_app:change_me@127.0.0.1:5432/hospital \
    SIM_DATABASE_URL=postgresql+asyncpg://jg_sim:change_me@127.0.0.1:5432/hospital \
    REDIS_URL=redis://127.0.0.1:6379/0 \
    MOCK_HOSPITAL_BASE_URL=http://127.0.0.1:8000/mock-hospital/v1 \
    OPENAI_CHAT_MODEL=gpt-6-luna \
    OPENAI_REASONING_EFFORT=none \
    OPENAI_EMBEDDING_MODEL=text-embedding-3-small \
    SMALLEST_VOICE_ID=chinmayi \
    SMALLEST_STT_LANGUAGE=hi

USER user
ENV HOME=/home/user
EXPOSE 7860
CMD ["/app/deploy/hf/start.sh"]
