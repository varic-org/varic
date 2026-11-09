"""The cloud plane's browser: Chromium INSIDE the cage (GENERAL_CHAT_SPLIT_PLAN Phase 4C).

`llm_core.browser` is the seam; this is the backend the cloud plane registers into it
(`devtools.apps.DevtoolsConfig.ready`). It renders HTML a MODEL wrote, which is untrusted
input reaching a browser — exactly the job the cage was built for (docs/CAGE_DESIGN.md
§2.4, §2.5), so this invents no posture of its own and reuses that one:

  • the same image, whose Chromium is baked at `/ms-playwright` (`Dockerfile.cage`) and is
    deliberately NOT in the API image — on this plane there is no in-process browser to
    fall back to, by construction;
  • the same `--cap-drop=ALL` / `no-new-privileges` / read-only rootfs / sized tmpfs /
    pids-memory-cpu caps / rootless-only rule as the boot phases;
  • the same isolated network as the capture phase — no default route, no DNS — so the
    page's network access is not a policy but an unreachable address;
  • the same HOST-DERIVED, containment-checked copy-out: the file the host opens is named
    by US, resolved, and refused if it leaves `/out`.

WHAT IS DIFFERENT, AND WHY IT IS LESS. A render needs one HTML file, so nothing else is
mounted: no checkout, no work volume, no spec, and NO ENVIRONMENT AT ALL. The boot phases
pass a scrubbed whitelist because customer code needs a toolchain; our own renderer on our
own image needs nothing, and an empty env is the only whitelist with no drift in it.

THE CONTAINER RUNS OUR CODE, NOT THE MODEL'S: `cage_entrypoint --phase render` calls
`llm_core.browser.render_with_playwright` — the same function the desktop plane runs
in-process — so one renderer serves both planes and the posture is the container's.

Tests: `devtools/cage/tests/test_browser_cage.py` (no podman; argv + copy-out).
"""

import os
import shutil
import subprocess
import tempfile

from llm_core import browser as seam
from llm_core import outputs

from .podman import _TMPFS_TMP_MB, DEFAULT_IMAGE, TwoPhaseNetworkPolicy
from .types import CageError, CageLimits

#: The file the host writes in and the file it reads out. HOST-DERIVED on both ends: the
#: entrypoint is told nothing about names, so `/out` can hold anything and the only thing
#: ever opened is this one.
HTML_NAME = 'page.html'
PDF_NAME = 'page.pdf'

#: The container's whole life. A static page with no network renders in seconds; this is
#: the backstop over `llm_core.browser.RENDER_TIMEOUT_MS`, which stops the page, and it
#: stops the container whether or not the page was stopped.
RENDER_WALL_S = 60


class CageBrowser:
    name = 'cage'
    isolated = True

    def __init__(self, image: str = DEFAULT_IMAGE, network_policy=None, podman_bin: str = 'podman'):
        self.image = image
        self.network_policy = network_policy or TwoPhaseNetworkPolicy()
        self.podman_bin = podman_bin
        self.limits = CageLimits()

    def available(self) -> bool:
        """Podman, and rootless. Under ROOTFUL podman container-root IS host-root over the
        mounted dirs and the userns boundary is gone silently — the same refusal
        `PodmanCageExecutor.boot_and_capture` makes, made before anything is written."""
        if not shutil.which(self.podman_bin):
            return False
        return not (hasattr(os, 'geteuid') and os.geteuid() == 0)

    def build_podman_argv(self, in_dir: str, out_dir: str) -> list[str]:
        return [
            self.podman_bin,
            'run',
            '--rm',
            '--cap-drop=ALL',
            '--security-opt=no-new-privileges',
            '--read-only',
            '--tmpfs',
            f'/tmp:rw,size={_TMPFS_TMP_MB}m,mode=1777',
            '--pids-limit',
            str(self.limits.pids),
            '--memory',
            f'{self.limits.mem_mb}m',
            '--memory-swap',
            f'{self.limits.mem_mb}m',
            '--cpus',
            str(self.limits.cpus),
            '--volume',
            f'{in_dir}:/in:ro',  # the model's HTML, read-only
            '--volume',
            f'{out_dir}:/out:rw',  # the rendered PDF, read back under containment
            *self.network_policy.capture_args(),  # no route, no DNS
            '--timeout',
            str(RENDER_WALL_S),
            self.image,
            'python',
            '-m',
            'devtools.cage.cage_entrypoint',
            '--phase',
            'render',
        ]

    def render_pdf(self, html: str) -> bytes:
        in_dir = tempfile.mkdtemp(prefix='render-in-')
        out_dir = tempfile.mkdtemp(prefix='render-out-')
        try:
            os.chmod(out_dir, 0o777)  # the container writes as a mapped uid
            with open(os.path.join(in_dir, HTML_NAME), 'w', encoding='utf-8') as f:
                f.write(html)
            argv = self.build_podman_argv(in_dir, out_dir)
            proc = self._run(argv, RENDER_WALL_S + 15)
            if proc.returncode != 0:
                # The entrypoint exits 0 on every handled outcome and writes its reason, so
                # a non-zero rc is the container never completing: spawn, OOM, or the
                # --timeout SIGKILL. Ours, and named as ours.
                raise CageError(
                    f'the render container exited {proc.returncode}: {(proc.stderr or "")[-200:]}'
                )
            return self._read_pdf(out_dir)
        finally:
            for d in (in_dir, out_dir):
                shutil.rmtree(d, ignore_errors=True)

    def _run(self, argv, timeout):
        try:
            return subprocess.run(
                argv, capture_output=True, text=True, timeout=timeout, cwd=tempfile.gettempdir()
            )
        except subprocess.TimeoutExpired as exc:
            raise CageError(f'the render exceeded its {RENDER_WALL_S}s wall') from exc
        except OSError as exc:
            raise CageError(f'failed to invoke podman ({self.podman_bin}): {exc}') from exc

    @staticmethod
    def _read_pdf(out_dir: str) -> bytes:
        """Read the one file we named, and nothing else.

        `/out` is writable by the container, so `page.pdf` may be a SYMLINK to a key on the
        box. realpath resolves it and the containment check refuses to read it — the guard
        `podman._read_result` keeps for a screenshot, kept here for the same reason.
        """
        path = os.path.join(out_dir, PDF_NAME)
        if os.path.realpath(path) != os.path.join(os.path.realpath(out_dir), PDF_NAME):
            raise CageError(f'{PDF_NAME} resolves outside the render directory; not read')
        if not os.path.isfile(path):
            raise CageError('the render produced no PDF')
        if os.path.getsize(path) > outputs.MAX_BYTES:
            raise CageError(
                f'the rendered PDF is larger than the {outputs.MAX_MB} MB a chat answer can carry'
            )
        with open(path, 'rb') as f:
            return f.read()


def register() -> None:
    """Offer this backend to the seam. Called from Django's app-ready so both the web
    process and the worker have it; re-registering the name replaces it, so a double
    ready() cannot queue two."""
    seam.register(CageBrowser())
