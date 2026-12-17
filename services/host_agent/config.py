from __future__ import annotations

import logging
import os
import re
import shutil
from dataclasses import dataclass

from credentials_core import private_reach

URL_ENV = 'VARIC_URL'
TOKEN_ENV = 'VARIC_HOST_TOKEN'
NAME_ENV = 'VARIC_HOST_NAME'
ROOT_ENV = 'VARIC_WORKSPACE_ROOT'
MIN_FREE_ENV = 'VARIC_HOST_MIN_FREE_GB'
IMAGE_ENV = 'VARIC_HOST_IMAGE'
KINDS_ENV = 'VARIC_HOST_WORK_KINDS'
LAUNCHER_ENV = 'VARIC_BOX_LAUNCHER'
RUNNER_CMD_ENV = 'VARIC_BOX_RUNNER_CMD'
RUNNER_STATE_ENV = 'VARIC_BOX_RUNNER_STATE'
ALLOW_HOST_AGENTS_ENV = 'VARIC_ALLOW_HOST_AGENTS'
#: The runtime store (plan R743): box /var/lib/varic-host/runtimes (install_host_agent.sh),
#: Mac ~/Library/Application Support/varic-runtimes (children.js). Empty: no pre-step.
RUNTIME_STORE_ENV = 'VARIC_RUNTIME_STORE'
MISE_BIN_ENV = 'VARIC_MISE_BIN'
RUNTIME_MAX_ENV = 'VARIC_RUNTIME_STORE_MAX_GB'

VERSIONS_FILE = '/etc/varic-host/versions'
DEFAULT_RUNTIME_MAX_GB = 20.0
_GB = re.compile(r'^\s*(\d+(?:\.\d+)?)\s*(?:gb?|gib)?\s*$', re.IGNORECASE)

log = logging.getLogger(__name__)

DEFAULT_ROOT = '/var/lib/varic-host/workspaces'

DEFAULT_MIN_FREE_GB = 10


class Misconfigured(RuntimeError):
    pass


@dataclass(frozen=True)
class Config:
    url: str
    token: str
    name: str
    workspace_root: str = DEFAULT_ROOT
    min_free_gb: int = DEFAULT_MIN_FREE_GB
    image: str = ''
    kinds: tuple = ('setup',)
    launcher: str = 'systemd'
    runner_cmd: str = 'varic-runner'
    runner_state: str = '/var/lib/varic-host/runners'
    allow_host_agents: bool = False
    runtime_store: str = ''
    mise_bin: str = ''
    runtime_store_max_gb: float = DEFAULT_RUNTIME_MAX_GB
    #: R797: the private hosts this worker may reach (VARIC_PRIVATE_ALLOW) and the public IP
    #: it says it connects out from (VARIC_PUBLIC_IP), both from host.env.
    reach: object = private_reach.EMPTY
    public_ip: str = ''
    #: Setup may run in a box (VM or Sysbox) when the machine can run one (`vm_run.choose`).
    #: A real worker always may; a Config built in code (tests, harnesses) never probes.
    setup_boxes: bool = False

    @property
    def base(self) -> str:
        return self.url.rstrip('/') + '/api/devtools'


def from_env(env=None) -> Config:
    env = os.environ if env is None else env
    url = (env.get(URL_ENV) or '').strip()
    token = (env.get(TOKEN_ENV) or '').strip()
    missing = [n for n, v in ((URL_ENV, url), (TOKEN_ENV, token)) if not v]
    if missing:
        raise Misconfigured(
            f'{", ".join(missing)} is not set. Write it into /etc/varic-host/host.env '
            'and restart varic-host-agent.'
        )
    try:
        reach = private_reach.load(env.get(private_reach.ENV, ''))
        public_ip = private_reach.public_ip(env.get(private_reach.PUBLIC_IP_ENV, ''))
    except private_reach.BadEntry as exc:
        raise Misconfigured(f'{exc} Fix it in /etc/varic-host/host.env and restart.') from None
    kinds = tuple(k.strip() for k in (env.get(KINDS_ENV) or 'setup').split(',') if k.strip())
    return Config(
        url=url,
        token=token,
        name=(env.get(NAME_ENV) or '').strip(),
        workspace_root=(env.get(ROOT_ENV) or DEFAULT_ROOT).strip(),
        min_free_gb=int(env.get(MIN_FREE_ENV) or DEFAULT_MIN_FREE_GB),
        image=(env.get(IMAGE_ENV) or '').strip(),
        kinds=kinds or ('setup',),
        launcher=(env.get(LAUNCHER_ENV) or '').strip()
        or ('systemd' if os.path.isdir('/run/systemd/system') else 'subprocess'),
        runner_cmd=(env.get(RUNNER_CMD_ENV) or 'varic-runner').strip(),
        runner_state=(env.get(RUNNER_STATE_ENV) or '/var/lib/varic-host/runners').strip(),
        allow_host_agents=(env.get(ALLOW_HOST_AGENTS_ENV) or '').strip() == '1',
        runtime_store=(env.get(RUNTIME_STORE_ENV) or '').strip(),
        mise_bin=(env.get(MISE_BIN_ENV) or '').strip(),
        runtime_store_max_gb=store_cap_gb(env.get(RUNTIME_MAX_ENV)),
        reach=reach,
        public_ip=public_ip,
        setup_boxes=True,
    )


def store_cap_gb(raw) -> float:
    """`20`, `20GB`, `1.5` all read; anything else is logged and the default used -- a typo in
    host.env must not crash-loop the agent (a test box, `20GB`)."""
    m = _GB.match(raw or '')
    if m and float(m.group(1)) > 0:
        return float(m.group(1))
    if (raw or '').strip():
        log.warning('%s=%r is not a size in GB; using %s', RUNTIME_MAX_ENV, raw,
                    DEFAULT_RUNTIME_MAX_GB)  # fmt: skip
    return DEFAULT_RUNTIME_MAX_GB


def _installed(name: str, path: str) -> str:
    try:
        with open(path) as fh:
            for line in fh:
                key, _, value = line.strip().partition('=')
                if key == name:
                    return value[:40]
    except OSError:
        pass
    return ''


def runner_version(path: str = VERSIONS_FILE) -> str:
    return _installed('runner', path)


#: The repo's VERSION two levels above this package: a checkout's root, and the packaged
#: desktop app's Resources/ (py/host_agent). An installed wheel has none; the installer's
#: record is the answer there.
_TREE_VERSION = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'VERSION')


def release_version(path: str = VERSIONS_FILE, tree: str = _TREE_VERSION) -> str:
    """The release this box was built with (the server's VERSION), '' when nothing names one."""
    found = _installed('release', path)
    if found:
        return found
    try:
        with open(tree) as fh:
            return fh.read().strip()[:40]
    except OSError:
        return ''


def free_gb(path: str) -> int:
    probe = path
    while probe and not os.path.isdir(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    try:
        return int(shutil.disk_usage(probe or '/').free / (1024**3))
    except OSError:
        return 0
