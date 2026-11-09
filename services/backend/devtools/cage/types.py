"""The cage executor contract (docs/CAGE_DESIGN.md §1.2, §5).

The swap point: `tasks.py` calls `CageExecutor.boot_and_capture(...)` and never
learns which isolation ran (inline / rootless-Podman / future microVM). Field
names/types are pinned so PR4 can wire the loop per §1.3 without shape drift.

`reason_code` drives the §8 basket metric: every value except `cage_error` is a
countable *honest* outcome (the repo, not us, is why the boot didn't render);
`cage_error` is the only real miss (our infra fault).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

# §5 honest-fail taxonomy. Machine tags for the boot-success basket metric.
REASON_OK = 'ok'
REASON_LOGIN_WALL = 'login_wall'
REASON_NEEDS_BACKEND = 'needs_backend'
REASON_NO_DEV_SERVER = 'no_dev_server'
REASON_BOOT_TIMEOUT = 'boot_timeout'
REASON_INSTALL_FAILED = 'install_failed'
REASON_INSTALL_EGRESS_BLOCKED = 'install_egress_blocked'
REASON_CAGE_ERROR = 'cage_error'

# Everything except cage_error counts as a §8 success (honest, actionable outcome).
HONEST_REASONS = frozenset(
    {
        REASON_OK,
        REASON_LOGIN_WALL,
        REASON_NEEDS_BACKEND,
        REASON_NO_DEV_SERVER,
        REASON_BOOT_TIMEOUT,
        REASON_INSTALL_FAILED,
        REASON_INSTALL_EGRESS_BLOCKED,
    }
)
ALL_REASONS = frozenset(HONEST_REASONS | {REASON_CAGE_ERROR})


@dataclass
class ScreenSpec:
    name: str
    route: str  # '/' leads; hints resolve against it (mirrors _discover_screens)


@dataclass
class CageLimits:
    install_wall_s: int = 180  # hard kill
    boot_wall_s: int = 90
    capture_wall_s: int = 60
    #: Setup's run phase. The WHOLE plan's wall, not one step's -- steps carry their own
    #: timeouts and this is the backstop above them. Set below celery's hard time_limit or
    #: the worker SIGKILLs mid `podman run` and orphans the container (a real incident on
    #: this box), which is what `test_run_wall_is_under_the_task_wall` pins.
    run_wall_s: int = 900
    cpus: float = 2.0
    mem_mb: int = 2048
    pids: int = 512
    work_disk_mb: int = 2048  # node_modules budget (100s of MB is normal)
    runtime: str = 'runc'  # "runc" (dev-grade) | "runsc" (gVisor, boot box) | future "kata"


@dataclass
class ScreenCapture:
    name: str  # matches the ScreenSpec.name the caller passed in
    png_bytes: bytes
    dump: dict  # whatever the cage reported for this screen; advisory, never names a file
    # GONE: `snapshot_html` — the frozen-DOM lane. Its producer and its host-side sanitizer
    # were both preview_core; see podman._read_snapshot's note.
    # L3: there is deliberately NO `route` here. A consumer must reconstruct the route and any
    # artifact filename HOST-SIDE from the `screens` list it passed to boot_and_capture — never
    # from cage output. Same host-derived-filename discipline the copy-out uses (see
    # PodmanCageExecutor._read_result B1): nothing the cage returns is trusted to name a file.


@dataclass
class BootResult:
    ok: bool
    reason: str = ''  # honest, user-facing failure copy when not ok
    reason_code: str = ''  # machine tag for the §8 basket metric (§5)
    detected_cmd: list[str] | None = None
    screens: list[ScreenCapture] = field(default_factory=list)
    install_ms: int = 0
    boot_ms: int = 0


@runtime_checkable
class CageExecutor(Protocol):
    def boot_and_capture(
        self,
        checkout_path: str,  # host path to the trusted --depth=1 clone (mounted RO)
        dev_cmd: list[str] | None,  # None → detect_dev_cmd runs INSIDE the cage
        screens: list[ScreenSpec],
        scrubbed_env: dict[str, str],  # whitelist ONLY — see §2.4
        limits: CageLimits,
    ) -> BootResult: ...


class CageError(RuntimeError):
    """Executor/infra fault (image, spawn, OOM) → reason_code=cage_error. This is
    the only outcome that counts as a real miss for the §8 metric; everything else
    is a repo-attributable honest outcome."""
