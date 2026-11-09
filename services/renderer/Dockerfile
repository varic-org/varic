# The render sidecar (docker-compose*.yml `renderer`): Chromium for the cloud plane's chat
# PDFs, in a container with NO network, reached over a unix socket on a shared tmpfs volume.
# Its own image on purpose: services/backend/Dockerfile.prod must never grow a browser, and
# Dockerfile.cage carries Node, a toolchain and a prewarm cache this has no use for.
# Build context is the REPO ROOT. No Django, no secrets, nothing of a customer's.
FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

COPY services/renderer/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# Chromium runtime libs installed EXPLICITLY — the same trixie (t64) set as
# services/backend/Dockerfile.cage, for the same reason (`--with-deps` mis-detects Debian
# slim). uid 10001 is the compose `user:` and the owner the socket volume is mounted with.
# procps is NOT optional: Playwright starts Chromium in a session of its own, so the wall
# finds it with `ps` (renderer/server.py `_kill_tree`). python:3.12-slim has no `ps`, and
# without it a render killed at the wall leaves its Chromium running.
RUN apt-get update && apt-get install -y --no-install-recommends procps \
        libnss3 libnspr4 libdbus-1-3 libatk1.0-0t64 libatk-bridge2.0-0t64 \
        libcups2t64 libdrm2 libxcb1 libxkbcommon0 libatspi2.0-0t64 libx11-6 \
        libxcomposite1 libxdamage1 libxext6 libxfixes3 libxrandr2 libgbm1 \
        libpango-1.0-0 libcairo2 libasound2t64 fonts-liberation fonts-noto-color-emoji \
    && rm -rf /var/lib/apt/lists/* \
    && playwright install chromium-headless-shell \
    && chmod -R a+rX /ms-playwright \
    && useradd -u 10001 -M -s /usr/sbin/nologin renderer \
    && mkdir -p /run/renderer \
    && chown 10001:10001 /run/renderer

# LAST, so an edit to the code never rebuilds the Chromium layer above.
COPY services/llm_core /app/llm_core
COPY services/renderer /app/renderer

USER 10001:10001
CMD ["python", "-m", "renderer.server"]
