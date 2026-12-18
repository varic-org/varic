#!/usr/bin/env bash
# Point a server at your varic and let it do the work. One command, one box.
#
# WHY A SCRIPT AND A UNIT rather than one `docker run`: the agent CREATES containers, so a
# containerised agent needs either `-v /var/run/docker.sock` — which makes it root on the box,
# a WORSE posture than the one we are replacing — or nested containers nobody here has
# measured. A `docker run` line comes back the day the nested posture is probed and passes.
#
# Run ON the box as a sudo-capable user:
#   bash install_host_agent.sh install --url https://uat.varic.ai --token <BOX_TOKEN> --name box-1
#   bash install_host_agent.sh verify        # "is this box complete?"
#   bash install_host_agent.sh upgrade       # re-install agent, runner + CLIs, keep the config
#   bash install_host_agent.sh software      # the agent and runner code only (box_bundle_smoke.sh)
#   add --allow-host-agents to install/upgrade to let agents with the sandbox off run on this
#   box as varic-host, which can read every project's secrets here: the box token, runner
#   env files, clones, other agents' chats (docs/RUNNER_SETUP.md). Off by default.
#   add --otel-endpoint URL to install/upgrade to send one OpenTelemetry trace per agent turn
#   to that OTLP/HTTP collector: it installs the agent's `otel` extra and writes the URL to
#   host.env. Off by default; once set, upgrade keeps the extra.
#   add --private-allow "10.20.0.0/16,100.64.0.0/10" to install/upgrade to write the private
#   ranges this worker may reach (VARIC_PRIVATE_ALLOW, R797) into host.env. An empty value
#   removes the line. Either re-applies the cage firewall. --public-ip IP writes the public
#   address it connects out from (VARIC_PUBLIC_IP), which Settings › About shows when the server
#   sees this worker connect from a private one; empty removes it.
#
# Run it FROM A CHECKOUT (or the /box/install.sh bundle) of the release this varic runs: the
# box runner is installed from that tree's services/runner, never from PyPI.
#
# Every phase is IDEMPOTENT — re-running is how you upgrade and how you repair a box someone
# changed by hand. UNPROVEN, and say it out loud: `upgrade` has never run against a live box.
# This repo bricked every upgraded install once already (0.2.20).
#
# What it deliberately does NOT do:
#   - mint the token (Settings → Workers does that, and shows it once)
#   - install BOTH container runtimes (podman if you have it, docker if you do not)
#   - require gVisor or an egress allowlist. Measured on an Ubuntu 22.04 worker box 2026-09-24: plain
#     docker + cap-drop + no-new-privileges + read-only + tmpfs ran a node:18 build on a node:20
#     host and left the host's toolchain untouched. That IS the promise. On docker it DOES keep
#     cages off link-local, private and CGNAT addresses (phase_cagenet): the metadata service.
set -euo pipefail

# ── Pins. The ONE place versions live. ────────────────────────────────────────
# Every CLI pin (and the Agent SDK's) is SOURCED from cli_versions.env, the file the runner
# boxes, the cloud images and the desktop app read. No fallback: a second copy of a version is
# how two boxes quietly run different agents, the exact drift the pin exists to prevent. The
# box bundle (box_bundle.sh) always carries the file beside this script.
_HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
. "$_HERE/cli_versions.env"
CLAUDE_PKG="@anthropic-ai/claude-code@${CLAUDE_VERSION}"
# The other CLIs a project can build with (R531): setup runs on the provider that writes
# the project's code, so a box needs the CLI for each. Same pins as the runner boxes. pi (Gemini,
# the user's own server) is the agent CLIs' copy (agent_clis), which the runner unit points at.
CODEX_PKG="@openai/codex@${CODEX_VERSION}"
NODE_MAJOR=22
NODE_MIN=22.19.0  # Pi, an agent harness, needs it

AGENT_USER="varic-host"
ETC_DIR="/etc/varic-host"
ENV_FILE="$ETC_DIR/host.env"
VENV="/opt/varic-host/venv"
UNIT="/etc/systemd/system/varic-host-agent.service"
# Ticket and scan units: `varic-box-runner@<work_id>` as its own user, in its own slice.
RUNNER_USER="varic-runner"
RUNNER_HOME="/var/lib/varic-runner"
RUNNER_ROOT="/opt/varic-box/runner"
# The runner and its import closure: llm_core imports these three at module load or on a path a
# ticket takes (credentials_core.private_reach imports setup_core.netguard, R797).
# box_bundle_smoke.sh fails when one is missing.
RUNNER_PKGS="runner llm_core credentials_core setup_core integrations plans_core"
BOX_ENV_DIR="/etc/varic-box-runner"
BOX_LOG_DIR="/var/log/varic-box"
SUDOERS="/etc/sudoers.d/varic-host"
# Present only when a varic server runs on this same machine (selfhost/box_isolation.sh apply).
ISOLATION="/usr/local/sbin/varic-box-isolation"
_SRC="$(cd "$_HERE/../.." && pwd)"
# An agent turn with the sandbox off runs its harness CLI on the host: the sandbox image's pins
# (cli_versions.env AGENT_*; agent.Dockerfile carries the same literals), in their own prefix.
AGENT_CLIS="/opt/varic-host/agent-clis"
# The language runtimes setup installs (R743): the store the host owns, filled by a throwaway
# fill container (the cage image), mounted read-only into every cage. mise is Varic's fetch-and-
# verify engine for it, never on any PATH. Both go with `varic-box uninstall` (/opt/varic-host,
# /var/lib/varic-host).
RUNTIME_STORE="/var/lib/varic-host/runtimes"
MISE_DIR="/opt/varic-host/mise"
# Setup boxes (R855): Lima where /dev/kvm exists (setup_engine/vm_run.py finds it here), else
# Sysbox under Docker. Neither: setup runs in the cage, as before.
LIMA_DIR="/opt/varic-host/lima"
APPARMOR_DIR="/etc/apparmor.d"
WORKSPACE_ROOT_DEFAULT="/var/lib/varic-host/workspaces"
# What the box warms up so a first capture is not also a 1.1G pull. A WARM CACHE STEP, not a
# gate: with egress open the container pulls its own image if this was skipped.
DEFAULT_IMAGE="node:22"

# The kernel-enforced backstop, and it is NOT optional. MEASURED on the production server 2026-09-24:
# under rootless podman with the cgroupfs manager a 256m-capped container allocated 800MB and
# /sys/fs/cgroup/memory.max was absent — the container's own --memory/--cpus/--pids-limit are
# ACCEPTED AND IGNORED there. These three lines are the only thing that actually protects the
# box. Carried forward from the dead varic-cage-worker.service. Do not remove them.
MEMORY_MAX="${VARIC_HOST_MEMORY_MAX:-3G}"
CPU_QUOTA="${VARIC_HOST_CPU_QUOTA:-200%}"
TASKS_MAX="${VARIC_HOST_TASKS_MAX:-2048}"

SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"

# Run a command AS the agent user, whether or not we are already root. `$SUDO -u ...`
# silently became `-u ...` when SUDO was empty (i.e. running as root), so `probe` died with
# "-u: command not found" on the first box it ever touched. One helper, both cases.
as_agent() {
  if [ "$(id -u)" -eq 0 ]; then
    runuser -u "$AGENT_USER" -- "$@"
  else
    sudo -u "$AGENT_USER" -- "$@"
  fi
}
as_user() {  # user, command... — as_agent for any user
  local who="$1"; shift
  if [ "$(id -u)" -eq 0 ]; then runuser -u "$who" -- "$@"; else sudo -u "$who" -- "$@"; fi
}
refused() { local rc=0; "$@" >/dev/null 2>&1 || rc=$?; [ "$rc" -eq 2 ]; }  # a helper's refusal
quiet() {  # run a command; print its output only when it fails
  local out="" rc=0
  out="$("$@" 2>&1)" || rc=$?
  [ "$rc" -eq 0 ] || { printf '%s\n' "$out" | tail -40 >&2; bad "failed ($rc): $*"; }
  return "$rc"
}
node_ok() {  # node is at least NODE_MIN
  command -v node >/dev/null 2>&1 || return 1
  local have=""
  have="$(node -v | cut -c2-)"
  [ "$(printf '%s\n' "$NODE_MIN" "$have" | sort -V | head -1)" = "$NODE_MIN" ]
}
say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
ok()  { printf '  \033[32mok\033[0m   %s\n' "$*"; }
bad() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; }
# systemctl that survives systemd re-executing under it (unattended-upgrades): wait, retry once.
sysd_retry() {
  $SUDO systemctl "$@" && return 0
  warn "systemctl $* failed — systemd may be re-executing (daily upgrade); retrying in 10s"
  sleep 10
  $SUDO systemctl daemon-reload || true
  $SUDO systemctl "$@"
}
warn(){ printf '  \033[33mwarn\033[0m %s\n' "$*"; }

VARIC_URL=""; BOX_TOKEN=""; BOX_NAME=""; WORKSPACE_ROOT="$WORKSPACE_ROOT_DEFAULT"; ALLOW_HOST_AGENTS=0; OTEL_ENDPOINT=""
PRIVATE_ALLOW=""; PRIVATE_ALLOW_SET=0; PUBLIC_IP=""; PUBLIC_IP_SET=0
CMD="${1:-verify}"; [ "$#" -gt 0 ] && shift || true
case "$CMD" in -h|--help) CMD="help" ;; esac
while [ "$#" -gt 0 ]; do
  case "$1" in
    --url)   VARIC_URL="$2"; shift 2 ;;
    --token) BOX_TOKEN="$2"; shift 2 ;;
    --name)  BOX_NAME="$2"; shift 2 ;;
    --workspace-root) WORKSPACE_ROOT="$2"; shift 2 ;;
    --allow-host-agents) ALLOW_HOST_AGENTS=1; shift ;;
    --otel-endpoint) OTEL_ENDPOINT="$2"; shift 2 ;;
    --private-allow) PRIVATE_ALLOW="$2"; PRIVATE_ALLOW_SET=1; shift 2 ;;
    --public-ip) PUBLIC_IP="$2"; PUBLIC_IP_SET=1; shift 2 ;;
    -h|--help) CMD="help"; shift ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

# ── base: what the agent itself shells out to ─────────────────────────────────
phase_base() {
  # `$SUDO env VAR=...` and never `$SUDO VAR=...`: with SUDO empty (already root) bash has
  # parsed `$SUDO` as the command word BEFORE expanding it, so the assignment becomes a
  # command name and the install dies with "DEBIAN_FRONTEND=noninteractive: command not
  # found". Found on the first box this script ever touched, 2026-09-24.
  say "base — git, python3, venv, curl"
  if command -v apt-get >/dev/null 2>&1; then
    # Fresh cloud VMs run unattended-upgrades in their first minutes and hold the dpkg lock;
    # every apt-get (ours and nodesource's) then failed at once with exit 100 (self-host e2e,
    # 2026-10-03). This makes apt WAIT for the lock instead. Harmless to leave in place.
    echo 'DPkg::Lock::Timeout "600";' | $SUDO tee /etc/apt/apt.conf.d/90varic-lock-wait >/dev/null
    $SUDO apt-get update -qq
    $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq \
      git python3 python3-venv python3-pip curl ca-certificates
  else
    warn "no apt-get — install git, python3, python3-venv and curl yourself"
  fi
  ok "base packages"
}

# ── runtime: ONE container runtime, never two ─────────────────────────────────
phase_runtime() {
  say "container runtime"
  if command -v podman >/dev/null 2>&1; then
    ok "podman $(podman --version 2>/dev/null | head -1) — already here, leaving docker alone"
    return 0
  fi
  if command -v docker >/dev/null 2>&1; then
    ok "docker $(docker --version 2>/dev/null | head -1) — already here"
    return 0
  fi
  # Neither. Install docker, reusing provision_runner_box.sh's body: it is what a runner box
  # already has, so on that box this whole phase is a no-op and zero new host dependency.
  curl -fsSL https://get.docker.com | $SUDO sh
  ok "docker installed"
}

# ── node + the agent CLIs on PATH, one per provider family (setup and the runner run the one
#    the project's model needs) + the agent turns' CLIs + gh (the runner opens PRs) ──
phase_clis() {
  say "node $NODE_MAJOR + claude $CLAUDE_VERSION + codex $CODEX_VERSION + agent CLIs (pi $AGENT_PI_VERSION) + gh"
  if ! node_ok; then
    # ${SUDO:+…}: as root SUDO is empty, and a bare `$SUDO -E bash -` ran `-E` as the command
    # (fresh-box e2e 2026-10-02 — every earlier box already had node, so nothing hit it).
    curl -fsSL "https://deb.nodesource.com/setup_${NODE_MAJOR}.x" | ${SUDO:+$SUDO -E} bash -
    $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq nodejs
    node_ok || { bad "node $(node -v 2>/dev/null) is older than $NODE_MIN"; exit 1; }
  fi
  ensure_cli claude "$CLAUDE_PKG" "$CLAUDE_VERSION"
  ensure_cli codex "$CODEX_PKG" "$CODEX_VERSION"
  agent_clis
  agent_tools
  runtime_mise
  if command -v gh >/dev/null 2>&1; then
    ok "gh $(gh --version | head -1)"
  elif command -v apt-get >/dev/null 2>&1; then
    # GitHub's own apt repository: Ubuntu 22.04's universe gh is years old.
    local key=/usr/share/keyrings/githubcli-archive-keyring.gpg
    curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg | $SUDO tee "$key" >/dev/null
    $SUDO chmod go+r "$key"
    echo "deb [arch=$(dpkg --print-architecture) signed-by=$key] https://cli.github.com/packages stable main" \
      | $SUDO tee /etc/apt/sources.list.d/github-cli.list >/dev/null
    $SUDO apt-get update -qq
    $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq gh
    ok "gh $(gh --version | head -1)"
  else
    warn "no apt-get — install gh yourself; the runner opens pull requests with it"
  fi
}

ensure_cli() {  # name, npm-spec, wanted-version — idempotent, pinned, never @latest
  local name="$1" pkg="$2" want="$3" have=""
  have="$(command -v "$name" >/dev/null 2>&1 && "$name" --version 2>/dev/null | head -1 || true)"
  case "$have" in
    *"$want"*) ok "$name $want"; return 0 ;;
  esac
  quiet $SUDO npm install -g "$pkg"
  ok "$name -> $want"
}

# codex is installed twice on purpose, both at CODEX_VERSION: on PATH (ensure_cli, the runner's)
# and in $AGENT_CLIS (agent turns run as varic-host off VARIC_CODEX_BIN, never PATH).
agent_pins() {  # the sandbox image's pinned harness CLIs, one npm spec each
  echo "@earendil-works/pi-coding-agent@$AGENT_PI_VERSION @openai/codex@$CODEX_VERSION @anthropic-ai/claude-code@$CLAUDE_VERSION"
}
agent_cli_version() {  # cli — its --version line; stdin closed: Pi reads a piped one as input
  local v=""
  v="$("$AGENT_CLIS/bin/$1" --version </dev/null 2>/dev/null | head -1)" && [ -n "$v" ] && echo "$v"
}
agent_clis() {  # the sandbox image's pinned harness CLIs, for agents with the sandbox off
  local pins="" cli stale=0
  pins="$(agent_pins)"
  for cli in pi codex claude; do agent_cli_version "$cli" >/dev/null || stale=1; done
  if [ "$stale" = 1 ] || [ "$(cat "$AGENT_CLIS/.pins" 2>/dev/null)" != "$pins" ]; then
    # shellcheck disable=SC2086  # one word per package
    quiet $SUDO npm install -g --prefix "$AGENT_CLIS" $pins
    echo "$pins" | $SUDO tee "$AGENT_CLIS/.pins" >/dev/null
  fi
  ok "agent CLIs $pins"
}

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1"; else shasum -a 256 "$1"; fi | awk '{print $1}'
}
agent_tools() {  # rg + fd beside the agent pi: its grep and find run them, and PI_OFFLINE=1 never fetches them
  local arch pin name up ver_key sha_key ver want stem url tmp
  case "$(uname -m)" in
    aarch64|arm64) arch=aarch64 pin=LINUX_ARM64 ;;
    x86_64|amd64) arch=x86_64 pin=LINUX_X64 ;;
    *) bad "no pinned rg/fd for $(uname -m)"; return 1 ;;
  esac
  for name in rg fd; do
    up="$(echo "$name" | tr '[:lower:]' '[:upper:]')"
    ver_key="AGENT_${up}_VERSION" sha_key="AGENT_${up}_SHA256_$pin"
    ver="${!ver_key}" want="${!sha_key}"
    case " $(agent_cli_version "$name") " in *" $ver "*) ok "agent $name $ver"; continue ;; esac
    if [ "$name" = rg ]; then
      stem="ripgrep-$ver-$arch-unknown-linux-musl"; url="https://github.com/BurntSushi/ripgrep/releases/download/$ver"
    else
      stem="fd-v$ver-$arch-unknown-linux-musl"; url="https://github.com/sharkdp/fd/releases/download/v$ver"
    fi
    tmp="$(mktemp -d)"
    curl -fsSL -o "$tmp/$stem.tar.gz" "$url/$stem.tar.gz"
    # The sha256 pinned in cli_versions.env, never a checksum file from the same release.
    if [ "$(sha256_of "$tmp/$stem.tar.gz")" != "$want" ]; then
      rm -rf "$tmp"; bad "$stem.tar.gz does not match $sha_key in cli_versions.env"; return 1
    fi
    tar -xzf "$tmp/$stem.tar.gz" -C "$tmp"
    $SUDO mkdir -p "$AGENT_CLIS/bin"
    $SUDO install -m 755 "$tmp/$stem/$name" "$AGENT_CLIS/bin/$name"
    rm -rf "$tmp"
    ok "agent $name -> $ver"
  done
}

mise_pin() {  # "<cli_versions.env key suffix> <release asset>" for this machine's arch
  case "$(uname -m)" in
    aarch64|arm64) echo "LINUX_ARM64 mise-v$MISE_VERSION-linux-arm64-musl" ;;
    x86_64|amd64) echo "LINUX_X64 mise-v$MISE_VERSION-linux-x64-musl" ;;
    *) return 1 ;;
  esac
}

runtime_mise() {  # the pinned static mise the fill container runs (setup_engine/runtime_install.py)
  local pin tmp asset
  read -r pin asset < <(mise_pin) || { bad "no pinned mise for $(uname -m)"; return 1; }
  local sha_key="MISE_SHA256_$pin" bin="$MISE_DIR/mise-$MISE_VERSION"
  if [ -x "$bin" ] && [ "$(sha256_of "$bin")" = "${!sha_key}" ]; then
    ok "mise $MISE_VERSION"
  else
    tmp="$(mktemp -d)"
    curl -fsSL -o "$tmp/mise" "https://github.com/jdx/mise/releases/download/v$MISE_VERSION/$asset"
    # The sha256 pinned in cli_versions.env, never a checksum file from the same release.
    if [ "$(sha256_of "$tmp/mise")" != "${!sha_key}" ]; then
      rm -rf "$tmp"; bad "$asset does not match $sha_key in cli_versions.env"; return 1
    fi
    $SUDO mkdir -p "$MISE_DIR"
    $SUDO install -m 755 "$tmp/mise" "$bin"
    rm -rf "$tmp"
    ok "mise -> $MISE_VERSION"
  fi
  $SUDO ln -sfn "$bin" "$MISE_DIR/mise"
}

# ── setup boxes: a VM per setup where the machine can run one, else Sysbox (R855) ──
phase_setupbox() {
  say "setup boxes — a VM (/dev/kvm) or a Sysbox container, each with Docker inside"
  local arch mem
  case "$(uname -m)" in
    aarch64|arm64) arch=ARM64 ;; x86_64|amd64) arch=X64 ;;
    *) warn "no setup box for $(uname -m) — setup runs in the container"; return 0 ;;
  esac
  mem="$(awk '/MemTotal/ {print int($2 / 1048576)}' /proc/meminfo)"
  if [ "$mem" -lt 15 ]; then
    warn "${mem} GB of memory; a setup box needs 16 — setup runs in the container"; return 0
  fi
  if [ -e /dev/kvm ]; then setupbox_lima "$arch"; else setupbox_sysbox "$arch"; fi
}

setupbox_lima() {  # the pinned Lima, the QEMU it drives on Linux, and /dev/kvm for the agent
  local sha_key="LIMA_SHA256_LINUX_$1" asset tmp
  asset="lima-$LIMA_VERSION-Linux-$([ "$1" = ARM64 ] && echo aarch64 || echo x86_64).tar.gz"
  if "$LIMA_DIR/bin/limactl" --version 2>/dev/null | grep -q " $LIMA_VERSION\$"; then
    ok "lima $LIMA_VERSION"
  else
    tmp="$(mktemp -d)"
    curl -fsSL -o "$tmp/$asset" "https://github.com/lima-vm/lima/releases/download/v$LIMA_VERSION/$asset"
    # The sha256 pinned in cli_versions.env, never a checksum file from the same release.
    if [ "$(sha256_of "$tmp/$asset")" != "${!sha_key}" ]; then
      rm -rf "$tmp"; bad "$asset does not match $sha_key in cli_versions.env"; return 1
    fi
    $SUDO rm -rf "$LIMA_DIR"; $SUDO mkdir -p "$LIMA_DIR"
    $SUDO tar -xzf "$tmp/$asset" -C "$LIMA_DIR"; rm -rf "$tmp"
    ok "lima -> $LIMA_VERSION"
  fi
  if command -v apt-get >/dev/null 2>&1; then
    if [ "$1" = ARM64 ]; then
      $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq qemu-system-arm qemu-efi-aarch64 qemu-utils
    else
      $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq qemu-system-x86 qemu-utils
    fi
  else
    warn "no apt-get — install QEMU yourself, Lima drives it on Linux"
  fi
  id "$AGENT_USER" >/dev/null 2>&1 || $SUDO useradd --system --create-home --shell /usr/sbin/nologin "$AGENT_USER"
  $SUDO usermod -aG kvm "$AGENT_USER"  # the unit restarts after this phase, with the group
  ok "setup runs in a fresh VM per run"
}

setupbox_sysbox() {  # no KVM: Sysbox system containers under Docker
  local sha_key="SYSBOX_SHA256_$1" deb tmp
  if ! command -v docker >/dev/null 2>&1 || ! command -v apt-get >/dev/null 2>&1; then
    warn "Sysbox needs Docker and apt — setup runs in the container"; return 0
  fi
  # First, whatever happens below: it never restarts Docker, and a busy box skips the install.
  sysbox_fuse_apparmor || return 1
  if $SUDO docker info --format '{{range $k, $v := .Runtimes}}{{$k}} {{end}}' 2>/dev/null | grep -qw sysbox-runc \
    && dpkg-query -W -f='${Version}' sysbox-ce 2>/dev/null | grep -q "^$SYSBOX_VERSION"; then
    ok "sysbox $SYSBOX_VERSION"; return 0
  fi
  # Installing Sysbox restarts Docker, which would end every running container on this box.
  if [ -n "$($SUDO docker ps -q 2>/dev/null)" ]; then
    warn "Sysbox is not installed: it restarts Docker and containers are running here — run 'upgrade' again when this worker is idle"
    return 0
  fi
  deb="sysbox-ce_${SYSBOX_VERSION}.linux_$([ "$1" = ARM64 ] && echo arm64 || echo amd64).deb"
  tmp="$(mktemp -d)"
  curl -fsSL -o "$tmp/$deb" "https://github.com/nestybox/sysbox/releases/download/v$SYSBOX_VERSION/$deb"
  if [ "$(sha256_of "$tmp/$deb")" != "${!sha_key}" ]; then
    rm -rf "$tmp"; bad "$deb does not match $sha_key in cli_versions.env"; return 1
  fi
  chmod 755 "$tmp"; chmod 644 "$tmp/$deb"
  quiet $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq jq "$tmp/$deb" || { rm -rf "$tmp"; return 1; }
  rm -rf "$tmp"
  $SUDO docker info --format '{{range $k, $v := .Runtimes}}{{$k}} {{end}}' 2>/dev/null | grep -qw sysbox-runc \
    || { bad "Sysbox installed but Docker does not list sysbox-runc"; return 1; }
  ok "setup runs in a fresh Sysbox container per run (sysbox $SYSBOX_VERSION)"
}

# Ubuntu 25.04+ ships an AppArmor profile for fusermount3 that allows FUSE mounts only under
# $HOME, /mnt, /media, /run/user and /tmp, so sysbox-fs's mount under /var/lib/sysboxfs is
# denied and no box starts ("failed to pre-register with sysbox-fs", Ubuntu 26.04, 2026-12-17).
# The profile includes local/fusermount3: add the two rules there, keep any other lines, and
# reload the profile only when a rule was missing. No Docker restart.
sysbox_fuse_apparmor() {
  local f="$APPARMOR_DIR/local/fusermount3" rule added=0
  [ -e "$APPARMOR_DIR/fusermount3" ] || return 0
  $SUDO mkdir -p "$APPARMOR_DIR/local"
  for rule in 'mount fstype=fuse options=(nosuid,nodev) options in (ro,rw) -> /var/lib/sysboxfs/**/,' \
    'umount /var/lib/sysboxfs/**/,'; do
    $SUDO grep -qxF "$rule" "$f" 2>/dev/null && continue
    if [ "$added" = 0 ] && [ -s "$f" ] && [ -n "$($SUDO tail -c1 "$f")" ]; then
      echo | $SUDO tee -a "$f" >/dev/null
    fi
    printf '%s\n' "$rule" | $SUDO tee -a "$f" >/dev/null; added=1
  done
  [ "$added" = 1 ] || return 0
  $SUDO apparmor_parser -r "$APPARMOR_DIR/fusermount3" || { bad "AppArmor did not reload fusermount3"; return 1; }
  ok "AppArmor lets sysbox-fs mount under /var/lib/sysboxfs"
}

# ── agent: the venv and the wheel ─────────────────────────────────────────────
traced() {
  [ -n "$OTEL_ENDPOINT" ] || $SUDO grep -q '^OTEL_EXPORTER_OTLP_' "$ENV_FILE" 2>/dev/null
}
phase_agent() {
  say "the agent"
  $SUDO mkdir -p "$(dirname "$VENV")"
  [ -d "$VENV" ] || $SUDO python3 -m venv "$VENV"
  # ONE wheel carries the engine: host_agent + setup_engine + setup_core + llm_core. No
  # monorepo checkout, no broker, no database.
  # From this tree only: its pyproject pins claude-agent-sdk to cli_versions.env, and the SDK's
  # own bundled claude goes, so the agent runs the claude phase_clis pinned.
  local pkg="$_SRC/services/host_agent"
  traced && pkg="$pkg[otel]"
  $SUDO "$VENV/bin/pip" install -q --upgrade "$pkg"
  $SUDO bash "$_HERE/drop_sdk_bundled_cli.sh" "$VENV/bin/python"
  # The release this tree is, not what the agent answers: the agent reads
  # /etc/varic-host/versions, which phase_runner (re)writes after this.
  ok "varic-host $(src_release)"
}

# The release this tree was built from (box_bundle.sh puts VERSION in the bundle).
src_release() { cat "$_SRC/VERSION" 2>/dev/null || echo unknown; }

# One value from /etc/varic-host/versions (runner | release), '?' when it names none.
installed_version() {
  local v
  v="$(sed -n "s/^$1=//p" "$ETC_DIR/versions" 2>/dev/null | head -1)"
  echo "${v:-?}"
}

# runner=<commit> and release=<VERSION>: what the agent reports and `varic-box status` prints.
# The agent reads it when it starts, so a running agent reports a new release once restarted:
# phase_unit restarts it on install and upgrade. `software` only lays code down (for
# box_bundle_smoke.sh, where no agent runs), so it restarts nothing.
write_versions() {
  local sha
  sha="$(git -C "$_SRC" rev-parse HEAD 2>/dev/null || cat "$_SRC/RUNNER_VERSION" 2>/dev/null || echo unknown)"
  $SUDO mkdir -p "$ETC_DIR"
  printf 'runner=%s\nrelease=%s\n' "$sha" "$(src_release)" | $SUDO tee "$ETC_DIR/versions" >/dev/null
  $SUDO chmod 644 "$ETC_DIR/versions"
  ok "varic-runner at $sha, release $(src_release)"
}

# ── runner: the ticket/scan runner, from THIS tree, in its own venv ───────────
# Laid out as the repo is (services/runner, services/llm_core, .claude/agents) because the
# runner finds its personas and data files relative to itself; a wheel would drop them.
# The same shape as the fleet's `maestro` wrapper, pinned to the tree this script ran from.
phase_runner() {
  say "the worker runner"
  [ -f "$_SRC/services/runner/main.py" ] || {
    bad "no services/runner beside this script — run it from a checkout of the release"; exit 2; }
  local new="$RUNNER_ROOT/src.new" sha=""
  $SUDO mkdir -p "$RUNNER_ROOT/bin"
  $SUDO rm -rf "$new"
  $SUDO mkdir -p "$new/services" "$new/.claude/agents"
  local pkg
  for pkg in $RUNNER_PKGS; do $SUDO cp -R "$_SRC/services/$pkg" "$new/services/"; done
  $SUDO cp "$_SRC"/.claude/agents/*.md "$new/.claude/agents/" 2>/dev/null \
    || warn "no .claude/agents — the runner's review personas will be skipped"
  $SUDO rm -rf "$RUNNER_ROOT/src"
  $SUDO mv "$new" "$RUNNER_ROOT/src"
  [ -d "$RUNNER_ROOT/venv" ] || $SUDO python3 -m venv "$RUNNER_ROOT/venv"
  # Everything the runner's package set reaches for, the LAZY imports included: llm_core
  # completes every HTTP wire over httpx, its sources speak MCP, and its SDK wire needs the
  # anthropic client. The first self-hosted box had `requests` alone, so the rulebook scan
  # died in "No module named 'httpx'" (first stranger install, 2026-11-30); the bundle check
  # imports modules and never ran the lazy paths. Same pins as the agent's pyproject.
  $SUDO "$RUNNER_ROOT/venv/bin/pip" install -q --upgrade requests "httpx>=0.28,<1" "mcp>=1.30.0,<2" "anthropic>=2.8.0,<3.0.0"
  $SUDO tee "$RUNNER_ROOT/bin/varic-runner" >/dev/null <<EOF
#!/bin/sh
PYTHONPATH=$RUNNER_ROOT/src/services exec $RUNNER_ROOT/venv/bin/python $RUNNER_ROOT/src/services/runner/main.py "\$@"
EOF
  $SUDO chmod 755 "$RUNNER_ROOT/bin/varic-runner"
  # A move's purge of the runner's own clone: root-owned so the runner user cannot rewrite what
  # sudo lets the agent run as it (sudoers.d-varic-host).
  $SUDO install -m 755 -o root -g root "$_SRC/services/host_agent/varic_box_purge.sh" "$RUNNER_ROOT/bin/varic-box-purge"
  # The one door to systemd: start/stop/reset-failed of one varic-box-runner@<id>. Laid down
  # here, before phase_boxrunner installs the sudoers that names it.
  $SUDO install -m 755 -o root -g root "$_SRC/services/host_agent/varic_box_unit.sh" "$RUNNER_ROOT/bin/varic-box-unit"
  # status, restart and uninstall, from the box itself (docs/RUNNER_SETUP.md).
  $SUDO install -m 755 -o root -g root "$_SRC/services/host_agent/varic_box.sh" /usr/local/bin/varic-box
  write_versions
}

# ── box runner units: user, directories, slice, template, sudoers ─────────────
# Every runner together gets what this box's RAM leaves after the agent's own MEMORY_MAX and a
# reserve for the OS (1/8 of RAM, at least 1G). A fixed 5G OOM-killed a ticket's build on a
# 15G box with 14G free. Floor: the old 5G, so a small box is never tighter than before --
# but never more than RAM less 1G, and never under 512M. VARIC_BOX_MEMORY_MAX overrides it.
MEMINFO="/proc/meminfo"
SLICE_DROPIN="/etc/systemd/system/varic-box.slice.d"
RUNNER_DROPIN="/etc/systemd/system/varic-box-runner@.service.d"
# A size systemd's MemoryMax= reads. The agent's cap may also be a share of RAM.
BOX_SIZE_RE='[0-9]+(\.[0-9]+)?[KMGT]?|infinity'
AGENT_SIZE_RE='[0-9]+(\.[0-9]+)?[KMGT%]?|infinity'

# A value in host.env; empty when it, or the file, is not there.
stored() { $SUDO sed -n "s/^$1=//p" "$ENV_FILE" 2>/dev/null | tail -n 1 || true; }

# MEMORY_MAX (the agent's) and BOX_MEMORY_MAX (the runners', empty = sized from RAM): the env
# var when given, else what an earlier install kept in host.env, so a plain `upgrade` keeps it.
memory_settings() {
  MEMORY_MAX="${VARIC_HOST_MEMORY_MAX:-$(stored VARIC_HOST_MEMORY_MAX)}"
  MEMORY_MAX="${MEMORY_MAX:-3G}"
  BOX_MEMORY_MAX="${VARIC_BOX_MEMORY_MAX:-$(stored VARIC_BOX_MEMORY_MAX)}"
  if ! printf '%s' "$MEMORY_MAX" | grep -Eqx "$AGENT_SIZE_RE"; then
    bad "VARIC_HOST_MEMORY_MAX=$MEMORY_MAX is not a memory size (like 3G, 1536M or 25%)"; exit 2
  fi
  if [ -n "$BOX_MEMORY_MAX" ] && ! printf '%s' "$BOX_MEMORY_MAX" | grep -Eqx "$BOX_SIZE_RE"; then
    bad "VARIC_BOX_MEMORY_MAX=$BOX_MEMORY_MAX is not a memory size (like 8G, 1536M or infinity)"; exit 2
  fi
}

# Writes an explicitly given VARIC_HOST_MEMORY_MAX / VARIC_BOX_MEMORY_MAX into host.env.
# Rewritten through tee, so the file keeps its mode and owner.
keep_memory_settings() {
  local key val rest
  for key in VARIC_HOST_MEMORY_MAX VARIC_BOX_MEMORY_MAX; do
    val="${!key:-}"
    [ -n "$val" ] || continue
    rest="$($SUDO grep -v "^$key=" "$ENV_FILE" || true)"
    { [ -z "$rest" ] || printf '%s\n' "$rest"; printf '%s=%s\n' "$key" "$val"; } \
      | $SUDO tee "$ENV_FILE" >/dev/null
  done
}

# One host.env line: $1 the key, $2 the value (empty removes it).
set_env_line() {
  local rest
  rest="$($SUDO grep -v "^$1=" "$ENV_FILE" || true)"
  { [ -z "$rest" ] || printf '%s\n' "$rest"; [ -z "$2" ] || printf '%s=%s\n' "$1" "$2"; } \
    | $SUDO tee "$ENV_FILE" >/dev/null
  ok "$1 ${2:-removed}"
}

# --private-allow / --public-ip (R797) into host.env: replaced when given, removed when given
# empty, kept otherwise. The agent refuses to start on a bad entry, naming it.
keep_network_settings() {
  [ "$PUBLIC_IP_SET" = 1 ] && set_env_line VARIC_PUBLIC_IP "$PUBLIC_IP"
  [ "$PRIVATE_ALLOW_SET" = 1 ] || return 0
  set_env_line VARIC_PRIVATE_ALLOW "$PRIVATE_ALLOW"
  # The cage firewall reads the list from host.env too; it ran before this phase.
  if [ -f "$EGRESS_UNIT" ]; then
    $SUDO systemctl restart varic-cage-egress || warn "the cage firewall did not apply: sudo journalctl -u varic-cage-egress"
  fi
}

# A systemd size in MiB ($2: RAM in MiB, for a percentage); empty for infinity.
size_mib() {
  awk -v s="$1" -v t="$2" 'BEGIN {
    if (s == "infinity") exit
    u = toupper(substr(s, length(s))); n = s + 0
    m = u == "T" ? 1048576 : u == "G" ? 1024 : u == "M" ? 1 : u == "K" ? 1 / 1024 : u == "%" ? t / 100 : 1 / 1048576
    printf "%d\n", n * m }'
}

box_memory_max() {
  if [ -n "$BOX_MEMORY_MAX" ]; then echo "$BOX_MEMORY_MAX"; return; fi
  local total agent reserve cap floor
  total=$(( $(awk '/^MemTotal:/ {print $2}' "$MEMINFO") / 1024 ))
  agent="$(size_mib "$MEMORY_MAX" "$total")"
  agent="${agent:-3072}"  # an unlimited agent: count the default it would otherwise have
  reserve=$(( total / 8 )); [ "$reserve" -lt 1024 ] && reserve=1024
  cap=$(( total - agent - reserve ))
  floor=5120; [ "$floor" -gt $(( total - 1024 )) ] && floor=$(( total - 1024 ))
  [ "$cap" -lt "$floor" ] && cap=$floor
  [ "$cap" -lt 512 ] && cap=512
  echo "${cap}M"
}

phase_boxrunner() {
  say "the runner's user, slice, unit template and sudoers"
  memory_settings
  # The agent's group owns the env directory below, so it must exist first.
  id "$AGENT_USER" >/dev/null 2>&1 || $SUDO useradd --system --create-home --shell /usr/sbin/nologin "$AGENT_USER"
  id "$RUNNER_USER" >/dev/null 2>&1 || $SUDO useradd --system --create-home --home-dir "$RUNNER_HOME" \
    --shell /usr/sbin/nologin "$RUNNER_USER"
  # NEVER in the docker group: it is root-equivalent, and this user runs an agent with
  # --dangerously-skip-permissions over a customer's repository.
  if id -nG "$RUNNER_USER" | tr ' ' '\n' | grep -qx docker; then
    $SUDO gpasswd -d "$RUNNER_USER" docker >/dev/null
  fi
  $SUDO mkdir -p "$RUNNER_HOME/repos" "$BOX_ENV_DIR" "$BOX_LOG_DIR"
  $SUDO chown -R "$RUNNER_USER:$RUNNER_USER" "$RUNNER_HOME"
  $SUDO chmod 700 "$RUNNER_HOME"
  # The agent writes each unit's env file itself (setgid dir, its group) — no secret transits
  # sudo — and systemd reads it as root. The runner user can read neither directory.
  $SUDO chown root:"$AGENT_USER" "$BOX_ENV_DIR" "$BOX_LOG_DIR"
  $SUDO chmod 2770 "$BOX_ENV_DIR"
  $SUDO chmod 2750 "$BOX_LOG_DIR"
  $SUDO install -m 644 "$_HERE/../deploy/varic-box.slice" /etc/systemd/system/varic-box.slice
  $SUDO install -m 644 "$_HERE/../deploy/varic-box-runner@.service" /etc/systemd/system/varic-box-runner@.service
  # Drop-ins, not an edited copy: the static files stay what is in the repo. The runner unit
  # gets the slice's cap, so neither can hold memory the other cannot use.
  local box_mem=""
  box_mem="$(box_memory_max)"
  $SUDO mkdir -p "$SLICE_DROPIN" "$RUNNER_DROPIN"
  printf '[Slice]\nMemoryMax=%s\n' "$box_mem" | $SUDO tee "$SLICE_DROPIN/memory.conf" >/dev/null
  printf '[Service]\nMemoryMax=%s\n' "$box_mem" | $SUDO tee "$RUNNER_DROPIN/memory.conf" >/dev/null
  local tmp=""
  tmp="$(mktemp)"
  cp "$_HERE/../deploy/sudoers.d-varic-host" "$tmp"
  if $SUDO visudo -cf "$tmp" >/dev/null; then
    $SUDO install -m 440 -o root -g root "$tmp" "$SUDOERS"
    ok "$SUDOERS"
  else
    rm -f "$tmp"; bad "sudoers.d-varic-host does not parse — not installed"; exit 1
  fi
  rm -f "$tmp"
  # daemon-reload re-applies a loaded unit's cgroup limits, so a live slice takes the new cap.
  $SUDO systemctl daemon-reload
  ok "varic-box-runner@ template + varic-box.slice (runners share $box_mem)"
  # The varic server shares this machine: its guard (selfhost/box_isolation.sh) now covers
  # the two users just made, not only the containers.
  if [ -x "$ISOLATION" ]; then
    if $SUDO "$ISOLATION" rules >/dev/null; then ok "this worker reaches the server here only through its front door"
    else warn "could not wall the server off from this worker: sudo $ISOLATION check"; fi
  fi
}

# ── cage network: setup cages never reach the box's neighbours ────────────────
# In a cage the classifier runs everything but privilege escalation, so this bridge is the
# wall in front of 169.254.169.254 (a cloud VM's credentials) and the private ranges the box
# can reach. The agent joins it by name when it exists (setup_engine/cage_net.py);
# varic-cage-egress.service keeps the iptables rules across reboots and docker restarts.
CAGE_NET="varic-setup-cage"
CAGE_SUBNET="${VARIC_CAGE_SUBNET:-172.30.213.0/24}"
EGRESS_UNIT="/etc/systemd/system/varic-cage-egress.service"
phase_cagenet() {
  say "setup cage network — no metadata service, no private ranges"
  if command -v podman >/dev/null 2>&1 || ! command -v docker >/dev/null 2>&1; then
    # The agent prefers podman, and rootless podman's slirp/pasta egress never crosses these
    # chains. The classifier still asks before a command names a private or metadata address.
    warn "podman worker: cage egress is not filtered here — see docs/SETUP_CAGE.md"
    return 0
  fi
  $SUDO docker network inspect "$CAGE_NET" >/dev/null 2>&1 \
    || $SUDO docker network create --driver bridge --ipv6=false --subnet "$CAGE_SUBNET" "$CAGE_NET" >/dev/null
  $SUDO install -m 755 "$_HERE/varic_cage_egress.sh" /usr/local/sbin/varic-cage-egress
  $SUDO install -m 644 "$_HERE/../deploy/varic-cage-egress.service" "$EGRESS_UNIT"
  $SUDO systemctl daemon-reload
  $SUDO systemctl enable varic-cage-egress >/dev/null 2>&1
  $SUDO systemctl restart varic-cage-egress
  ok "$CAGE_NET guarded (varic-cage-egress.service)"
}

# ── images: WARM, not a gate ──────────────────────────────────────────────────
phase_images() {
  say "warming the default image"
  local rt=""
  rt="$(command -v podman || command -v docker || true)"
  [ -n "$rt" ] || { warn "no runtime yet — skipping the warm pull"; return 0; }
  if as_agent "$rt" pull "$DEFAULT_IMAGE" >/dev/null 2>&1; then
    ok "$DEFAULT_IMAGE cached"
  else
    # NOT a failure. With egress open the container pulls its own image on first use.
    warn "could not pre-pull $DEFAULT_IMAGE — the first capture will pull it itself"
  fi
}

# ── user + unit ───────────────────────────────────────────────────────────────
phase_unit() {
  say "user, config and the systemd unit"
  memory_settings
  id "$AGENT_USER" >/dev/null 2>&1 || $SUDO useradd --system --create-home --shell /usr/sbin/nologin "$AGENT_USER"
  # docker needs group membership; podman is rootless and does not.
  if command -v docker >/dev/null 2>&1 && ! command -v podman >/dev/null 2>&1; then
    $SUDO usermod -aG docker "$AGENT_USER" || warn "could not add $AGENT_USER to the docker group"
  fi
  $SUDO mkdir -p "$ETC_DIR" "$WORKSPACE_ROOT"
  $SUDO chown -R "$AGENT_USER:$AGENT_USER" "$WORKSPACE_ROOT"
  # Only the agent writes the runtime store (through its fill container); 0755, so the cage's
  # --user can read and run it through the read-only mount.
  $SUDO install -d -o "$AGENT_USER" -g "$AGENT_USER" -m 0755 "$RUNTIME_STORE"

  if [ -n "$VARIC_URL$BOX_TOKEN$BOX_NAME" ] || [ ! -f "$ENV_FILE" ]; then
    [ -n "$VARIC_URL" ] || { bad "--url is required on the first install"; exit 2; }
    [ -n "$BOX_TOKEN" ] || { bad "--token is required on the first install (Settings → Workers mints one)"; exit 2; }
    # 600, and written by a heredoc rather than echoed: the token must never reach a shell
    # history or a process list.
    $SUDO install -m 600 -o "$AGENT_USER" -g "$AGENT_USER" /dev/null "$ENV_FILE"
    $SUDO tee "$ENV_FILE" >/dev/null <<EOF
VARIC_URL=$VARIC_URL
VARIC_HOST_TOKEN=$BOX_TOKEN
VARIC_HOST_NAME=${BOX_NAME:-$(hostname)}
VARIC_WORKSPACE_ROOT=$WORKSPACE_ROOT
VARIC_HOST_MIN_FREE_GB=10
VARIC_HOST_WORK_KINDS=setup,tickets,rulebook_scan,agents
EOF
    $SUDO chmod 600 "$ENV_FILE"; $SUDO chown "$AGENT_USER:$AGENT_USER" "$ENV_FILE"
    ok "$ENV_FILE (600)"
  else
    # A box installed before it could run tickets (or agents) asked for less. Widen those exact
    # stock lines; a hand-narrowed list is the operator's and is left alone.
    $SUDO sed -i -e 's/^VARIC_HOST_WORK_KINDS=setup$/VARIC_HOST_WORK_KINDS=setup,tickets,rulebook_scan,agents/' \
      -e 's/^VARIC_HOST_WORK_KINDS=setup,tickets,rulebook_scan$/VARIC_HOST_WORK_KINDS=setup,tickets,rulebook_scan,agents/' "$ENV_FILE"
    ok "$ENV_FILE kept as it is"
  fi
  if [ "$ALLOW_HOST_AGENTS" = 1 ]; then
    $SUDO sed -i '/^VARIC_ALLOW_HOST_AGENTS=/d' "$ENV_FILE"
    echo 'VARIC_ALLOW_HOST_AGENTS=1' | $SUDO tee -a "$ENV_FILE" >/dev/null
    warn "agents with the sandbox off run on this worker as $AGENT_USER, which can read every project's secrets here"
  fi
  if [ -n "$OTEL_ENDPOINT" ]; then
    $SUDO sed -i '/^OTEL_EXPORTER_OTLP_ENDPOINT=/d' "$ENV_FILE"
    echo "OTEL_EXPORTER_OTLP_ENDPOINT=$OTEL_ENDPOINT" | $SUDO tee -a "$ENV_FILE" >/dev/null
    ok "agent traces go to $OTEL_ENDPOINT"
  fi
  keep_memory_settings
  keep_network_settings

  $SUDO tee "$UNIT" >/dev/null <<EOF
[Unit]
Description=varic worker agent
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$AGENT_USER
EnvironmentFile=$ENV_FILE
Environment=VARIC_PI_BIN=$AGENT_CLIS/bin/pi VARIC_CODEX_BIN=$AGENT_CLIS/bin/codex VARIC_CLAUDE_BIN=$AGENT_CLIS/bin/claude
# The runtime store (R743). In the unit, not host.env: host.env is kept across upgrades, so an
# existing box gets these by re-running this installer. host.env, read after, may override the
# cap (VARIC_RUNTIME_STORE_MAX_GB). No ProtectSystem here; if one is ever added,
# $RUNTIME_STORE must be in ReadWritePaths=.
Environment=VARIC_RUNTIME_STORE=$RUNTIME_STORE VARIC_MISE_BIN=$MISE_DIR/mise VARIC_RUNTIME_STORE_MAX_GB=20
ExecStart=$VENV/bin/varic-host run
Restart=always
RestartSec=10

# THE RESOURCE BACKSTOP, AND IT IS NOT OPTIONAL. The container's own --memory/--cpus/
# --pids-limit are ACCEPTED AND IGNORED under rootless podman with the cgroupfs manager
# (measured on the production server: a 256m container allocated 800MB). These three are kernel
# enforced and are the only thing standing between a runaway install and the box.
MemoryMax=$MEMORY_MAX
MemorySwapMax=0
CPUQuota=$CPU_QUOTA
TasksMax=$TASKS_MAX

# NO NoNewPrivileges here, deliberately: with it, sudo cannot start a runner unit
# (sudoers.d-varic-host grants varic-box-unit: start/stop of varic-box-runner@<id> only). The
# runner units keep it.
PrivateTmp=yes
# Where the agent leaves the server's last answer for varic-box status (client.note_contact).
RuntimeDirectory=varic-host
RuntimeDirectoryPreserve=restart

[Install]
WantedBy=multi-user.target
EOF
  $SUDO systemctl daemon-reload
  # restart, not `enable --now`: a re-enroll rewrites the token above, and an agent already
  # running would keep polling with the one it replaced.
  $SUDO systemctl enable varic-host-agent
  # Retried: Ubuntu's daily apt upgrade can re-exec systemd mid-call ("D-Bus connection
  # terminated while waiting for jobs") — seen on a fresh 26.04 box, 2026-10-03.
  sysd_retry restart varic-host-agent
  ok "varic-host-agent enabled"
}

# ── probe: MEASURE what this box can do ───────────────────────────────────────
phase_probe() {
  say "probe — what this worker can actually do"
  local out=""
  # `probe` is a standalone verb in help, so it must answer honestly when the box has not
  # been installed yet rather than erroring out of a missing config file.
  if [ ! -x "$VENV/bin/varic-host" ]; then
    bad "no agent on this worker yet — run 'install' first, then 'probe'"
    return 1
  fi
  local envargs=()
  [ -r "$ENV_FILE" ] && mapfile -t envargs < <(grep -vE '^\s*(#|$)' "$ENV_FILE")
  if ! out="$(as_agent env "${envargs[@]}" "$VENV/bin/varic-host" probe 2>&1)"; then
    printf '%s\n' "$out"
    bad "this worker cannot start a container — it will refuse work until that is fixed"
    return 1
  fi
  printf '%s\n' "$out" | sed 's/^/  /'
  # Reported, never refused on: an unenforced cgroup is the NORMAL case under rootless
  # podman, and the systemd unit above is what covers it.
  case "$out" in
    *"cgroup_enforced: False"*)
      warn "per-container limits are NOT kernel enforced here — the unit's MemoryMax/CPUQuota/TasksMax is what protects this worker" ;;
    *) ok "per-container limits are kernel enforced" ;;
  esac
  case "$out" in
    *"host_unchanged: False"*) bad "the host's toolchain CHANGED during the probe — that is the one promise this worker makes"; return 1 ;;
    *) ok "host toolchain unchanged by a container build" ;;
  esac
}

# The runtime store (R743): the pinned mise, the store folder the agent writes, and the unit
# lines that point the agent at both. Any one missing and every setup runs without runtimes.
verify_runtime_store() {
  local fail=0 pin asset sha_key
  if read -r pin asset < <(mise_pin); then
    sha_key="MISE_SHA256_$pin"
    if [ -x "$MISE_DIR/mise" ] && [ "$(sha256_of "$MISE_DIR/mise")" = "${!sha_key}" ]; then
      ok "$(printf '%-14s %s' mise "$MISE_VERSION (pinned sha256)")"
    else
      bad "$MISE_DIR/mise is missing or not the pinned mise $MISE_VERSION — re-run install"; fail=1
    fi
  else
    bad "no pinned mise for $(uname -m)"; fail=1
  fi
  if $SUDO test -d "$RUNTIME_STORE" && [ "$($SUDO stat -c '%U' "$RUNTIME_STORE" 2>/dev/null)" = "$AGENT_USER" ]; then
    ok "runtime store $RUNTIME_STORE"
  else
    bad "$RUNTIME_STORE missing or not owned by $AGENT_USER — re-run install"; fail=1
  fi
  local line
  for line in "VARIC_RUNTIME_STORE=$RUNTIME_STORE" "VARIC_MISE_BIN=$MISE_DIR/mise"; do
    if ! grep -q "^Environment=.*$line" "$UNIT" 2>/dev/null; then
      bad "the unit does not set $line — re-run install"; fail=1
    fi
  done
  [ "$fail" = 0 ] && ok "the unit points the agent at the store and mise"
  return "$fail"
}

# ── verify: "did I forget something?" ─────────────────────────────────────────
phase_verify() {
  say "verify — is this worker complete?"
  local fail=0
  _need() {  # name, command, why
    if command -v "$1" >/dev/null 2>&1; then
      ok "$(printf '%-14s %s' "$1" "$($2 2>/dev/null | head -1)")"
    else
      bad "$(printf '%-14s MISSING — %s' "$1" "$3")"; fail=1
    fi
  }
  _need git     "git --version"      "the worker clones and worktrees every repo it serves"
  _need python3 "python3 --version"  "the agent itself (3.10 is enough — measured)"
  _need node    "node --version"     "hosts the agent CLIs"
  if command -v node >/dev/null 2>&1 && ! node_ok; then
    bad "$(printf '%-14s %s' node "older than $NODE_MIN, which Pi needs — re-run upgrade")"; fail=1
  fi
  _need claude  "claude --version"   "agent CLI — runs work on Anthropic models"
  _need codex   "codex --version"    "agent CLI — runs work on OpenAI models"
  agent_cli_version pi >/dev/null \
    || { bad "$(printf '%-14s MISSING — %s' pi "agent CLI — runs work on Google models and your own server; re-run upgrade")"; fail=1; }
  _need gh      "gh --version"       "the runner opens pull requests with it"
  verify_agent_clis || fail=1
  verify_runtime_store || fail=1
  if $SUDO grep -q '^VARIC_ALLOW_HOST_AGENTS=1' "$ENV_FILE" 2>/dev/null; then
    warn "agents with the sandbox off run on the host here (--allow-host-agents)"
  fi
  if traced; then
    "$VENV/bin/python" -c 'import opentelemetry.sdk, opentelemetry.exporter.otlp.proto.http' 2>/dev/null \
      && ok "agent traces on (otel extra installed)" \
      || { bad "OTEL_* is set in $ENV_FILE but the otel extra is missing — re-run upgrade"; fail=1; }
  fi
  if command -v podman >/dev/null 2>&1 || command -v docker >/dev/null 2>&1; then
    ok "$(printf '%-14s %s' runtime "$( (podman --version || docker --version) 2>/dev/null | head -1)")"
  else
    bad "no container runtime — every project build runs in one, always"; fail=1
  fi
  [ -f "$ENV_FILE" ] && ok "$ENV_FILE present" || { bad "$ENV_FILE missing — re-run install"; fail=1; }
  [ -x "$VENV/bin/varic-host" ] && ok "agent $("$VENV/bin/varic-host" version)" || { bad "agent not installed"; fail=1; }
  systemctl is-enabled varic-host-agent >/dev/null 2>&1 && ok "unit enabled" || warn "unit not enabled"
  # The backstop is the whole reason this box is safe to leave running. Its absence is a
  # FAILURE, not a note: a doc claiming the container caps protect the box is false here.
  if grep -q '^MemoryMax=' "$UNIT" 2>/dev/null && grep -q '^TasksMax=' "$UNIT" 2>/dev/null; then
    ok "unit carries the resource backstop"
  else
    bad "the unit has no MemoryMax/TasksMax — a runaway install can take this worker down"; fail=1
  fi
  if command -v docker >/dev/null 2>&1 && ! command -v podman >/dev/null 2>&1; then
    if $SUDO docker network inspect "$CAGE_NET" >/dev/null 2>&1 \
      && systemctl is-active varic-cage-egress >/dev/null 2>&1 \
      && $SUDO iptables -C DOCKER-USER -s "$($SUDO docker network inspect -f '{{range .IPAM.Config}}{{.Subnet}}{{end}}' "$CAGE_NET")" -j VARIC-CAGE >/dev/null 2>&1; then
      ok "setup cages cannot reach private or metadata addresses"
    else
      bad "cage egress guard missing — a setup could reach this VM's metadata service; re-run install"; fail=1
    fi
  fi
  if [ -x "$ISOLATION" ]; then
    if $SUDO "$ISOLATION" check >/dev/null 2>&1; then ok "the server on this machine is walled off from this worker"
    else bad "this worker can reach the server's database here — sudo $ISOLATION check"; fail=1; fi
  fi
  # ── the runner half: tickets and scans ──
  [ -x "$RUNNER_ROOT/bin/varic-runner" ] && ok "runner $(installed_version runner), release $(installed_version release)" \
    || { bad "runner not installed — re-run install"; fail=1; }
  [ -f /etc/systemd/system/varic-box-runner@.service ] && ok "varic-box-runner@ template" \
    || { bad "varic-box-runner@.service missing"; fail=1; }
  [ -f /etc/systemd/system/varic-box.slice ] && ok "varic-box.slice" \
    || { bad "varic-box.slice missing"; fail=1; }
  if [ -f "$SLICE_DROPIN/memory.conf" ] && [ -f "$RUNNER_DROPIN/memory.conf" ]; then
    ok "runners share $(sed -n 's/^MemoryMax=//p' "$SLICE_DROPIN/memory.conf") of memory"
  else
    bad "the runners' memory cap is not sized for this worker — re-run upgrade"; fail=1
  fi
  if $SUDO test -f "$SUDOERS" && $SUDO visudo -cf "$SUDOERS" >/dev/null 2>&1; then
    ok "$SUDOERS parses"
  else
    bad "$SUDOERS missing or broken — the agent cannot start a runner"; fail=1
  fi
  local unit_helper="$RUNNER_ROOT/bin/varic-box-unit" purge_helper="$RUNNER_ROOT/bin/varic-box-purge"
  if [ "$(stat -c '%U:%G %a' "$unit_helper" 2>/dev/null)" = "root:root 755" ] \
    && [ "$(stat -c '%U:%G %a' "$purge_helper" 2>/dev/null)" = "root:root 755" ]; then
    ok "sudo helpers are root-owned"
  else
    bad "$unit_helper or $purge_helper missing or not root:root 755 — re-run install"; fail=1
  fi
  if as_agent sudo -n -l "$unit_helper" start 1 >/dev/null 2>&1; then
    ok "agent may start a runner unit"
  else
    bad "the agent may not run varic-box-unit — check $SUDOERS"; fail=1
  fi
  # The helper is the gate: it must refuse a second unit before it reaches systemctl.
  if as_agent sudo -n -l /usr/bin/systemctl start ssh.service >/dev/null 2>&1 \
    || ! refused as_agent "$unit_helper" start 1 ssh.service; then
    bad "the agent may start OTHER units through sudo — $SUDOERS or varic-box-unit is too wide"; fail=1
  else
    ok "agent may start nothing else"
  fi
  if as_agent sudo -n -l -u "$RUNNER_USER" "$purge_helper" o-r >/dev/null 2>&1 \
    && refused as_agent "$purge_helper" o-r x \
    && ! as_agent sudo -n -l "$purge_helper" o-r >/dev/null 2>&1; then
    ok "agent may purge a repo as $RUNNER_USER, one name, never as root"
  else
    bad "the purge rule in $SUDOERS is missing or too wide — a move leaves code on this worker"; fail=1
  fi
  if grep -q '^NoNewPrivileges=yes' "$UNIT" 2>/dev/null; then
    bad "the agent unit still sets NoNewPrivileges — sudo cannot start a runner under it"; fail=1
  fi
  if id "$RUNNER_USER" >/dev/null 2>&1; then
    if id -nG "$RUNNER_USER" | tr ' ' '\n' | grep -qx docker; then
      bad "$RUNNER_USER is in the docker group — that is root on this worker"; fail=1
    else
      ok "$RUNNER_USER is not in the docker group"
    fi
    if as_user "$RUNNER_USER" test -r "$ENV_FILE"; then
      bad "$RUNNER_USER can read $ENV_FILE — the worker token must stay the agent's"; fail=1
    else
      ok "$RUNNER_USER cannot read $ENV_FILE"
    fi
  else
    bad "no $RUNNER_USER user — re-run install"; fail=1
  fi
  if [ "$fail" -ne 0 ]; then
    printf '\n\033[31mIncomplete worker.\033[0m Re-run: bash %s install --url ... --token ...\n' "$0"
    return 1
  fi
  printf '\n\033[32mBox is complete.\033[0m\n'
}

verify_agent_clis() {  # each answers --version; a failure only when host runs need it
  local cli v rc=0 report=warn
  local why="unused here: agents with the sandbox off are not allowed (--allow-host-agents)"
  if $SUDO grep -q '^VARIC_ALLOW_HOST_AGENTS=1' "$ENV_FILE" 2>/dev/null; then
    report=bad why="agents with the sandbox off run it; re-run upgrade"
  fi
  for cli in pi codex claude rg fd; do
    if v="$(agent_cli_version "$cli")"; then
      ok "$(printf '%-14s %s' "agent $cli" "$v")"
    else
      "$report" "$(printf '%-14s BROKEN — %s' "agent $cli" "--version failed; $why")"
      [ "$report" = warn ] || rc=1
    fi
  done
  return "$rc"
}

phase_help() {
  sed -n '2,/^set -euo pipefail/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'
}

case "$CMD" in
  install) phase_base; phase_runtime; phase_clis; phase_agent; phase_runner; phase_boxrunner; phase_cagenet; phase_setupbox; phase_unit; phase_images; phase_probe; phase_verify ;;
  # phase_unit keeps host.env, rewrites the unit and restarts the agent. Runner units are not
  # in the agent's cgroup, so a running ticket survives it and the new agent adopts it.
  upgrade) phase_clis; phase_agent; phase_runner; phase_boxrunner; phase_cagenet; phase_setupbox; phase_unit; phase_verify ;;
  software) phase_agent; phase_runner ;;
  probe)   phase_probe ;;
  verify)  phase_verify ;;
  help)    phase_help ;;
  *) echo "usage: $0 {install|upgrade|software|probe|verify|help} [--url URL --token TOKEN --name NAME] [--allow-host-agents] [--otel-endpoint URL] [--private-allow LIST] [--public-ip IP]" >&2; exit 2 ;;
esac
