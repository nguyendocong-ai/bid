FROM node:22-bookworm-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    bash \
    ca-certificates \
    curl \
    git \
    less \
    procps \
    ripgrep \
    unzip \
    && rm -rf /var/lib/apt/lists/*

RUN npm install -g @openai/codex @anthropic-ai/claude-code \
    && rm -rf /root/.npm

COPY codex_service.js /opt/codex-docker/codex_service.js

ENV CODEX_HOME=/root/.codex
WORKDIR /workspace

CMD ["codex"]
