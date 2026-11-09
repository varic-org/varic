"""Executor selection (docs/CAGE_DESIGN.md §1.2).

`get_executor()` is the single swap point, chosen by VARIC_PREVIEW_EXECUTOR. Default
`inline` (today's behaviour, no isolation) so PR2 changes nothing until PR4/D flips
the default to `cage`.
"""

import os


def get_executor(name: str | None = None):
    name = (name or os.environ.get('VARIC_PREVIEW_EXECUTOR', 'inline')).strip().lower()
    if name == 'cage':
        from .podman import PodmanCageExecutor

        return PodmanCageExecutor()
    from .inline import InlineExecutor

    return InlineExecutor()


def cage_enabled_for(project_id) -> bool:
    """Per-project gate for the cage executor (Option B, done safely).

    True iff EITHER the blunt global override is on, OR this project is in the
    env allowlist. The project logic lives HERE, not inside get_executor() —
    the task resolves a name and passes it in explicitly.

    Precedence:
      - both env unset               => inline for ALL projects (zero behavior change)
      - VARIC_CAGE_PROJECT_IDS=7,12   => only projects 7 and 12 use the cage
      - VARIC_PREVIEW_EXECUTOR=cage   => global force (unchanged escape hatch / harness)
    """
    if os.environ.get('VARIC_PREVIEW_EXECUTOR', '').strip().lower() == 'cage':
        return True
    allowlist = {
        p.strip() for p in os.environ.get('VARIC_CAGE_PROJECT_IDS', '').split(',') if p.strip()
    }
    return str(project_id) in allowlist
