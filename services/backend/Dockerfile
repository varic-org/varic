# Build context is the REPO ROOT (compose: context ., dockerfile services/backend/…)
# so the shared service libraries are copied next to the app — the
# structural reason the old backend-dir context forced byte-copied preview code
# (Phase E dedup). The frontend/nginx image in the
# same compose already builds from root.
# ── P3b B1: the vendor-CLI layer ──────────────────────
# Pins come from infra/scripts/cli_versions.env — THE one home, shared with the
# runner boxes and the desktop app, so a ticket cannot behave differently depending
# on where it ran. Each CLI must report its pin or the build fails. Built in a node
# stage and copied in whole, so the app layers below stay cache-hot when only app
# code changes.
# node 22: pi needs >= 22.19.
FROM node:22-slim AS vendor-clis
COPY infra/scripts/cli_versions.env /tmp/cli_versions.env
RUN . /tmp/cli_versions.env && npm install -g --no-fund --no-audit \
    "@anthropic-ai/claude-code@${CLAUDE_VERSION}" \
    "@openai/codex@${CODEX_VERSION}" \
    "@earendil-works/pi-coding-agent@${AGENT_PI_VERSION}" \
    && claude --version | grep -Fw "$CLAUDE_VERSION" \
    && codex --version | grep -Fw "$CODEX_VERSION" \
    && pi --version </dev/null 2>&1 | grep -Fw "$AGENT_PI_VERSION" \
    && mkdir /clibin && cp -P /usr/local/bin/claude /usr/local/bin/codex /usr/local/bin/pi /clibin/
# pi's grep and find run rg and fd, and with PI_OFFLINE=1 it never fetches them: the pinned
# upstream builds every other plane stages, each checked against its pinned sha256.
RUN . /tmp/cli_versions.env && set -e; apt-get update && apt-get install -y --no-install-recommends curl ca-certificates; \
    case "$(dpkg --print-architecture)" in \
      arm64) cpu=aarch64 rg="$AGENT_RG_SHA256_LINUX_ARM64" fd="$AGENT_FD_SHA256_LINUX_ARM64" ;; \
      amd64) cpu=x86_64 rg="$AGENT_RG_SHA256_LINUX_X64" fd="$AGENT_FD_SHA256_LINUX_X64" ;; \
      *) echo "no pinned rg/fd for $(dpkg --print-architecture)"; exit 1 ;; \
    esac; \
    cd /tmp; rgs="ripgrep-$AGENT_RG_VERSION-$cpu-unknown-linux-musl"; fds="fd-v$AGENT_FD_VERSION-$cpu-unknown-linux-musl"; \
    curl -fsSLO "https://github.com/BurntSushi/ripgrep/releases/download/$AGENT_RG_VERSION/$rgs.tar.gz"; \
    curl -fsSLO "https://github.com/sharkdp/fd/releases/download/v$AGENT_FD_VERSION/$fds.tar.gz"; \
    printf '%s  %s\n' "$rg" "$rgs.tar.gz" "$fd" "$fds.tar.gz" | sha256sum -c -; \
    tar -xzf "$rgs.tar.gz"; tar -xzf "$fds.tar.gz"; cp "$rgs/rg" "$fds/fd" /clibin/

# MongoDB's official MCP server, which the backend runs for a MongoDB connection: infra/hosted/
# mongodb's committed lockfile, no optional packages and no install scripts, so the tree is pure JS
# (the one the desktop app downloads). It must report its pin (cli_versions.env) or the build fails.
FROM node:22-slim AS hosted-mongodb
COPY infra/scripts/cli_versions.env /tmp/cli_versions.env
COPY infra/hosted/mongodb/package.json infra/hosted/mongodb/package-lock.json /opt/varic/hosted/mongodb/
RUN . /tmp/cli_versions.env && cd /opt/varic/hosted/mongodb \
    && npm ci --omit=optional --ignore-scripts --no-audit --no-fund \
    && MDB_MCP_LOGGERS=stderr MDB_MCP_TELEMETRY=disabled node node_modules/mongodb-mcp-server/dist/index.js --version \
       | grep -Fx "$MONGODB_MCP_VERSION"

FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y \
    gcc \
    git \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY services/backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# P3b B1: node runtime + the three pinned vendor CLIs (claude / codex / pi) + pi's rg and fd,
# from the stage above. The web process historically had none — "cloud cannot run a
# CLI" was only ever "nobody gave it one" (ONE_MODEL_LAYER §2.3). Dispatch stays DARK
# behind VARIC_CLOUD_CLI_DIALECTS regardless of these binaries existing (B3).
COPY --from=vendor-clis /usr/local/bin/node /usr/local/bin/node
COPY --from=vendor-clis /usr/local/lib/node_modules /usr/local/lib/node_modules
# The bin entries are npm's own RELATIVE symlinks into ../lib/node_modules (claude is a
# platform ELF launcher, pi a node script, that resolve package resources through that path),
# so they are carried as a directory copy — single-file COPY dereferences and breaks them.
COPY --from=vendor-clis /clibin/ /usr/local/bin/
# The hosted MCP servers, run with the node above (VARIC_HOSTED_*, read by integrations/hosted).
COPY --from=hosted-mongodb /opt/varic/hosted/mongodb /opt/varic/hosted/mongodb
ENV VARIC_HOSTED_NODE=node
ENV VARIC_HOSTED_MONGODB_DIR=/opt/varic/hosted/mongodb
RUN claude --version && codex --version && pi --version </dev/null && rg --version && fd --version

COPY services/backend /app
# The shared cores, importable as top-level packages with zero runtime path tricks (/app is on sys.path via cwd for
# manage.py/gunicorn/celery alike).
COPY services/credentials_core /app/credentials_core
COPY services/integrations /app/integrations
COPY services/llm_core /app/llm_core
COPY services/rulebook_core /app/rulebook_core
COPY services/lessons_core /app/lessons_core
COPY services/knowledge_core /app/knowledge_core
COPY services/plans_core /app/plans_core
COPY services/resolver_core /app/resolver_core
COPY services/setup_core /app/setup_core
COPY services/agents_core /app/agents_core
COPY services/setup_engine /app/setup_engine
