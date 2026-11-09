# The agent sandbox image (plan §2): the three harness CLIs, pinned, the tools they shell out
# to, and Python with a C toolchain for a project's tests and native builds. Built locally on
# first use; the tag is a hash of this file, so a change rebuilds (sandbox.open_box).
# It is built with NO context (sandbox._build feeds it on stdin), so it cannot read
# infra/scripts/cli_versions.env: these literals are copies of CLAUDE_VERSION, AGENT_CODEX_VERSION,
# AGENT_PI_VERSION and the AGENT_RG_* / AGENT_FD_* pins there, and
# infra/scripts/tests/test_cli_version_lockstep.py fails on drift.
FROM node:22-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends git curl ca-certificates \
    python3 python3-pip python3-venv make g++ \
 && rm -rf /var/lib/apt/lists/*
# pi's grep and find run rg and fd: the pinned upstream builds every other plane stages, not
# Debian's older ones, each checked against its pinned sha256.
RUN set -e; case "$(dpkg --print-architecture)" in \
      arm64) cpu=aarch64 \
        rg=800b1e7206afe799dfb5a6901f23147cfaabe0e52210538100f61e86e1740915 \
        fd=d76c4317f7d5dba69f8a2a15856c90c777e7f0dd4e85f0de8c76de6992c374d4 ;; \
      amd64) cpu=x86_64 \
        rg=33e15bcf1624b25cdd2a55813a47a2f95dbe126268203e76aa6a585d1e7b149c \
        fd=761c72dc8e120d85b22292063be8a796e2eeb20eb3e4f38b8fa2343ccf3514a7 ;; \
      *) echo "no pinned rg/fd for $(dpkg --print-architecture)"; exit 1 ;; \
    esac; \
    cd /tmp; \
    rgs=ripgrep-15.2.0-$cpu-unknown-linux-musl; fds=fd-v10.5.0-$cpu-unknown-linux-musl; \
    curl -fsSLO https://github.com/BurntSushi/ripgrep/releases/download/15.2.0/$rgs.tar.gz; \
    curl -fsSLO https://github.com/sharkdp/fd/releases/download/v10.5.0/$fds.tar.gz; \
    printf '%s  %s\n' "$rg" "$rgs.tar.gz" "$fd" "$fds.tar.gz" | sha256sum -c -; \
    tar -xzf $rgs.tar.gz; tar -xzf $fds.tar.gz; \
    install -m 755 $rgs/rg $fds/fd /usr/local/bin/; \
    rm -rf /tmp/ripgrep-* /tmp/fd-*
RUN npm install -g @earendil-works/pi-coding-agent@1.0.2 @openai/codex@0.156.1 \
    @anthropic-ai/claude-code@2.1.314 \
 && npm cache clean --force
