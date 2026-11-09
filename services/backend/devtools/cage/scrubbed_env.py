"""Scrubbed cage env (docs/CAGE_DESIGN.md §2.4).

The env is CONSTRUCTED, never FILTERED from os.environ — a whitelist cannot leak a
variable we forgot to blacklist. Every value is a deterministic container literal; the
ONLY names read from os.environ are two NON-SECRET ops pointers — PLAYWRIGHT_BROWSERS_PATH
(a mounted pre-warmed browser cache, PR3 §3.2 tier 1, defaulting to the image's baked path)
and VARIC_CAGE_PROXY_URL (where the phase-1 container should send CONNECTs — a hint only;
§3.1). This is the token boundary (§5): no VARIC_GIT_TOKEN / DB creds / redis URL /
Anthropic key can cross into the cage.

PR3 (§3.1, §3.2): the package manager is CONFIGURED to use the allowlist proxy + the warmed
caches (the hint layer below). The REAL egress boundary is the phase-1 netns that routes only
to the proxy — untrusted postinstall overrides HTTP_PROXY/npmrc, so these are hints, not the
wall. The pre-warm pointers (esbuild binary, node-gyp headers, skip-browser-download) make the
common install tail fetch NOTHING at all.

NOTE (deviation from the literal §2.4 wording, which lists PATH under the whitelist):
PATH is a CONSTANT here, not `os.environ['PATH']`. build_scrubbed_env runs in the
trusted worker on the HOST, but the value is injected into the CONTAINER via `podman -e`
— the host's PATH (a macOS/nvm path) is meaningless and would break `node`/`npm`
resolution inside the cage. The inline executor, which really needs the host PATH,
builds its own `{**os.environ}` env and does NOT consume this dict.
"""

import os
import re

from setup_core import cage_argv

CAGE_WORK = '/work'  # writable work volume (node_modules cache lives here)
# HOME must be WRITABLE: only /tmp, /work, /out are writable (rootfs is --read-only). JS
# toolchains write $HOME (~/.cache, ~/.config, postinstalls, gitconfig); a read-only HOME
# throws EROFS → the boot fails and gets MIS-classified as install_failed/boot_timeout
# (blamed on the repo), depressing the §8 number and masking cage faults. So HOME lives on
# the work tmpfs; the entrypoint creates it. (M3)
CAGE_HOME = CAGE_WORK + '/home'
CAGE_TMPDIR = '/tmp'
CAGE_PORT = 5291  # fixed dev-server port inside the cage
PLAYWRIGHT_CACHE_DEFAULT = '/ms-playwright'
DEFAULT_PATH = '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin'

# Pre-warm cache paths (§3.2 tier 1). Baked read-only into Dockerfile.cage so the top install
# offenders fetch NOTHING. The env below points the toolchains at them.
PREWARM_ROOT = '/opt/varic-cache'
PREWARM_NPM_CACHE = PREWARM_ROOT + '/npm'  # seeded into /work/.npm by the install phase
PREWARM_ESBUILD_BIN = PREWARM_ROOT + '/esbuild/bin/esbuild'  # esbuild skips its postinstall fetch
PREWARM_NODE_GYP_DIR = PREWARM_ROOT + '/node-gyp'  # node-gyp headers for the pinned Node

# The allowlist proxy the phase-1 container is CONFIGURED to CONNECT through (hint only — the
# netns is the wall, §3.1). `host.containers.internal` is Podman's host alias; the boot box maps
# it to the trusted-zone proxy. Non-secret ops pointer, so an os.environ override is fine.
CAGE_PROXY_DEFAULT = 'http://host.containers.internal:8118'

# The blacklist exists ONLY for the security test to assert against — the build below
# never consults it. Enforcement is structural: we construct, we don't filter.
# AUTHORITATIVE copy. The orchestrator mirrors this in app_env_policy.py (_FORBIDDEN_KEYS /
# _RESERVED_PREFIXES); kept in sync by services/orchestrator/tests/test_app_env_policy_drift.py::
# ReservedSetDriftTest — do NOT edit one without the other.
FORBIDDEN_KEYS = frozenset(
    {
        'VARIC_GIT_TOKEN',
        'CREDENTIAL_ENCRYPTION_KEY',
        'CELERY_BROKER_URL',
        'ANTHROPIC_API_KEY',
        'DJANGO_SECRET_KEY',
        'REDIS_PASSWORD',
        'POSTGRES_DB',
        'POSTGRES_USER',
        'POSTGRES_PASSWORD',
        'POSTGRES_HOST',
        'POSTGRES_PORT',
    }
)


# \Z (not $) so a trailing newline is rejected — Python '$' matches before a final '\n'.
_ENV_NAME_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*\Z')

# Names the user layer may NEVER set beyond the exact FORBIDDEN_KEYS: anything under a
# control-owned prefix (npm/playwright config pointers + ALL of varic's own VARIC_* ops
# vars). Stripped from the user layer at boot AND rejected at write time (api.py / web.py)
# so the stored set == the effective set. Keep in sync with the frontend RESERVED_ENV
# (apps/frontend/src/utils/appEnv.ts) and the orchestrator mirror (app_env_policy.py).
RESERVED_PREFIXES = ('NPM_CONFIG_', 'PLAYWRIGHT_', 'VARIC_')


def _valid_env_name(k) -> bool:
    """A POSIX-shaped env var name: starts with a letter/underscore, then
    letters/digits/underscores. Rejects non-str, empty, '=', NUL, spaces, trailing '\\n'."""
    return isinstance(k, str) and bool(_ENV_NAME_RE.match(k))


def strip_env_quotes(v: str):
    """Dotenv semantics for a pasted `KEY="value"` line: strip ONE pair of MATCHING
    surrounding quotes (single or double); unmatched/absent quotes pass through. Applied
    at write time (api.py put_app_env) so a stored literal quote never reaches the
    booting app's config (live cal.com finding: 'Invalid rewrites found' → exit 1).
    Mirrored as orchestrator app_env_policy.strip_env_quotes."""
    if isinstance(v, str) and len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
        return v[1:-1]
    return v


def user_env_rejection(name) -> str | None:
    """Why a user-supplied env var name may NOT reach the booting app (None ⇒ allowed).
    The SINGLE source for both the boot-time strip and the write/create validation. Does
    NOT check control-var collisions — those are context-specific (the caller adds
    `k not in control`)."""
    if not _valid_env_name(name):
        return 'not a valid environment variable name'
    if name in FORBIDDEN_KEYS:
        return 'reserved (a varic secret)'
    if name.startswith(RESERVED_PREFIXES):
        return 'reserved (managed by varic)'
    return None


def user_app_env(project) -> dict[str, str]:
    """The project owner's own app-env layer, validated and unquoted. Nothing else.

    The cloud twin of `orchestrator.app_env_policy.project_app_env`: the same "which names
    are refused" rule the project env editor writes through. Read through the reverse
    OneToOne with a default, because a project with no credential row raises
    `RelatedObjectDoesNotExist` rather than answering empty. Values are quote-stripped at
    write time, but rows stored before that may still carry a matching pair.
    """
    cred = getattr(project, 'credential', None) if project is not None else None
    user = cred.app_env if cred is not None else {}
    return {k: strip_env_quotes(str(v)) for k, v in user.items() if user_env_rejection(k) is None}


def build_scrubbed_env(project=None) -> dict[str, str]:
    """Whitelist env for the cage boot, plus the project owner's own app-env layer.

    The CONTROL layer (below) is constructed, never filtered — a whitelist cannot leak a
    var we forgot to blacklist. The USER layer (project.credential.app_env, decrypted) is
    merged UNDER control: a user var can never (a) reintroduce a FORBIDDEN secret key,
    (b) clobber a control var, or (c) carry a malformed name. Control is spread LAST so it
    ALWAYS wins on any collision — defense in depth even if a control key slipped the filter.

    NPM_CONFIG_REGISTRY is deliberately NOT set — the real egress boundary is the netns
    (PR3 §3.1); npmrc/HTTP_PROXY are only hints that untrusted install scripts can override."""
    proxy = os.environ.get('VARIC_CAGE_PROXY_URL') or CAGE_PROXY_DEFAULT
    control = {
        'PATH': DEFAULT_PATH,  # container path, NOT the host's — see module note
        'HOME': CAGE_HOME,
        'TMPDIR': CAGE_TMPDIR,
        'LANG': 'C.UTF-8',
        'LC_ALL': 'C.UTF-8',
        'NODE_ENV': 'development',
        'BROWSER': 'none',
        'PORT': str(CAGE_PORT),
        'CI': '1',
        'VARIC_UX_PREVIEW': '1',
        # ── pre-warm pointers (§3.2 tier 1): the common install tail fetches nothing ──
        'PLAYWRIGHT_BROWSERS_PATH': os.environ.get('PLAYWRIGHT_BROWSERS_PATH')
        or PLAYWRIGHT_CACHE_DEFAULT,
        'PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD': '1',  # Chromium is baked — never re-download
        # NOTE (live-found 2026-07-25, gate check 7): ESBUILD_BINARY_PATH is deliberately
        # NOT exported. esbuild's install script VALIDATES the pointed-at binary against the
        # version the repo resolved (`esbuild --version` must match exactly) and FAILS the
        # install on a mismatch — a single baked binary cannot satisfy arbitrary repos, so
        # exporting it turned every vite repo into install_failed. esbuild is a small
        # allowlisted download through the proxy; the npm cache prewarm still covers the
        # common tail. Re-introduce only behind a resolved-version match.
        'npm_config_devdir': PREWARM_NODE_GYP_DIR,  # node-gyp headers come from the baked cache
        'NPM_CONFIG_CACHE': CAGE_WORK
        + '/.npm',  # writable; the install phase seeds it from PREWARM_NPM_CACHE
        'NPM_CONFIG_UPDATE_NOTIFIER': 'false',
        'NPM_CONFIG_FUND': 'false',
        'NPM_CONFIG_AUDIT': 'false',
        'COREPACK_HOME': CAGE_WORK + '/.corepack',
        'COREPACK_ENABLE_DOWNLOAD_PROMPT': '0',
        # ── proxy HINT layer (§3.1): configures the PM to CONNECT through the allowlist proxy.
        # NOT the boundary — the phase-1 netns is. NO_PROXY keeps the phase-2 localhost capture
        # (and any localhost install step) off the proxy. Shared with the setup cage. ──
        **cage_argv.proxy_env(proxy),
    }

    # No project (prewarm/tests/CLI) ⇒ the control whitelist (+ the TURBO default below).
    # The user layer activates ONLY for a project that carries app_env.
    safe_user = {k: v for k, v in user_app_env(project).items() if k not in control}
    # control LAST ⇒ it always wins on any collision the filter might have missed.
    env = {**safe_user, **control}
    # Turbo 2's strict env mode strips the injected PORT — a turborepo app boots on its
    # own default port and the capture polls CAGE_PORT to timeout. A DEFAULT, not a
    # control var (setdefault AFTER the merge: a user-supplied value wins), so it is
    # deliberately excluded from CONTROL_NAMES below. Mirrored by app_env_policy.
    env.setdefault('TURBO_ENV_MODE', 'loose')
    return env


# The EXACT control-layer key names varic owns — the single source of truth for "a user var
# may not use this name" (LOW-1). Derived from the constructed control dict so it can NEVER
# drift from build_scrubbed_env. Includes names NOT covered by RESERVED_PREFIXES (PATH, HOME,
# TMPDIR, NODE_ENV, HTTP_PROXY, the lowercase npm_config_devdir, …). The orchestrator mirrors
# this as app_env_policy._CONTROL_NAMES; kept in sync by
# services/orchestrator/tests/test_app_env_policy_drift.py::ReservedSetDriftTest — do NOT
# edit one without the other. build_scrubbed_env() (no project) returns the control layer plus the
# TURBO_ENV_MODE default, which is subtracted here: it is a user-overridable DEFAULT, not a
# control var — rejecting the name at write time would contradict "a user value wins".
CONTROL_NAMES = frozenset(build_scrubbed_env().keys()) - {'TURBO_ENV_MODE'}
