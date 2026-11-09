"""The ONE Django read of `VARIC_SETUP_CAGE_ENABLED`.

Until this module existed, Django read the flag nowhere: three docstrings and a comment
mentioned it and nothing consulted it. So `/setup/status/` advertised `supported: true` on a
box that could never start a container, and `/setup/capture/` accepted, cloned and queued a
task that would return `blocked_by` into a void. The person pressed a button, got no error, and
nothing ever changed.

**It reads `setup_core.flag`, the same function the container constructor reads.** The first
cut imported `orchestrator.setup_cage` for the answer -- and `orchestrator` is not in the
backend image, so `/api/devtools/me/` (which calls this unconditionally) raised
`ModuleNotFoundError` for every user on the real box. `setup_core` IS in the image, beside the
other shared libraries, and is stdlib-only, so both planes read one parser with one default:
ON unless the deployment says otherwise. `docs/SETUP_CAGE.md` says why varic.ai says otherwise.

Nothing here caches. The flag is process env, read once per request at the cost of a dict
lookup, and a cached answer would survive a deploy that changed it.
"""

from __future__ import annotations

from setup_core import flag

#: Re-exported so a test on this side can assert it is the SAME name the orchestrator reads.
ENABLED_ENV = flag.ENABLED_ENV


def cage_enabled() -> bool:
    """Whether THIS deployment is allowed to start a setup container.

    A deployment-level fact, not a per-project one: it says what the box can do, and the
    project's own `setup_enabled` says whether it is wanted.
    """
    return flag.cage_enabled()
