"""The cage: a reusable untrusted-execution primitive (docs/CAGE_DESIGN.md).

Public surface for the executor swap point (§1.2): a caller asks
`get_executor().boot_and_capture(...)` to install and boot a repo and gets back a §5
reason_code; the container/proxy internals live below and never leak into the caller.

`scrubbed_env` is reached directly by the API for env-key validation (project create,
app-env save), so this package is imported eagerly on paths that never spawn a container.
"""

from .egress_proxy import (
    DEFAULT_ALLOWLIST,
    AllowlistProxyServer,
    host_allowed,
    load_allowlist,
    screen_connect,
)
from .executor import cage_enabled_for, get_executor
from .inline import InlineExecutor
from .podman import EGRESS_NETWORK, PodmanCageExecutor, TwoPhaseNetworkPolicy
from .scrubbed_env import FORBIDDEN_KEYS, build_scrubbed_env
from .types import (
    ALL_REASONS,
    HONEST_REASONS,
    REASON_BOOT_TIMEOUT,
    REASON_CAGE_ERROR,
    REASON_INSTALL_EGRESS_BLOCKED,
    REASON_INSTALL_FAILED,
    REASON_LOGIN_WALL,
    REASON_NEEDS_BACKEND,
    REASON_NO_DEV_SERVER,
    REASON_OK,
    BootResult,
    CageError,
    CageExecutor,
    CageLimits,
    ScreenCapture,
    ScreenSpec,
)

__all__ = [
    'get_executor',
    'cage_enabled_for',
    'InlineExecutor',
    'PodmanCageExecutor',
    'TwoPhaseNetworkPolicy',
    'EGRESS_NETWORK',
    'AllowlistProxyServer',
    'DEFAULT_ALLOWLIST',
    'load_allowlist',
    'host_allowed',
    'screen_connect',
    'build_scrubbed_env',
    'FORBIDDEN_KEYS',
    'BootResult',
    'CageError',
    'CageExecutor',
    'CageLimits',
    'ScreenCapture',
    'ScreenSpec',
    'ALL_REASONS',
    'HONEST_REASONS',
    'REASON_OK',
    'REASON_LOGIN_WALL',
    'REASON_NEEDS_BACKEND',
    'REASON_NO_DEV_SERVER',
    'REASON_BOOT_TIMEOUT',
    'REASON_INSTALL_FAILED',
    'REASON_INSTALL_EGRESS_BLOCKED',
    'REASON_CAGE_ERROR',
]
