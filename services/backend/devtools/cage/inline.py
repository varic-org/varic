"""InlineExecutor — boot with NO container isolation (docs/CAGE_DESIGN.md §1.2).

The `VARIC_PREVIEW_EXECUTOR=inline` default: runs install → boot directly on the host
with the host env (a dev laptop only) — the scrubbed cage env would point HOME/PATH at
container-only paths, so inline overlays only the control MARKERS (this is a marker, not
a sandbox). The same marker set is the orchestrator's `app_env_policy._CONTROL_MARKERS`,
and `scrubbed_env.CONTROL_NAMES` is the authoritative list both are pinned against.
"""

import os

from .boot import run_boot_and_capture
from .scrubbed_env import CAGE_PORT
from .types import BootResult, CageError, CageLimits, ScreenSpec


class InlineExecutor:
    def boot_and_capture(
        self,
        checkout_path: str,
        dev_cmd: list[str] | None,
        screens: list[ScreenSpec],
        scrubbed_env: dict[str, str],
        limits: CageLimits,
    ) -> BootResult:
        # No isolation: inherit the host env + the control markers (parity with the
        # orchestrator's app_env_policy._CONTROL_MARKERS). The passed scrubbed_env is the
        # CAGE contract; inline honours the signature but must boot with a usable host
        # HOME/PATH.
        env = {
            **os.environ,
            'VARIC_UX_PREVIEW': '1',
            'NODE_ENV': os.environ.get('NODE_ENV', 'development'),
            'BROWSER': 'none',
            'PORT': str(CAGE_PORT),
            'CI': '1',
        }
        try:
            return run_boot_and_capture(checkout_path, dev_cmd, screens, env, limits)
        except CageError as exc:
            from .types import REASON_CAGE_ERROR

            return BootResult(ok=False, reason=str(exc), reason_code=REASON_CAGE_ERROR)
