"""Whether a queued unit holds the credential it will spend, asked by the claim.

Split from `host_work.py` (which calls it per candidate inside the claim lock): the question
is about keys, not about queues, and it is the one place a box claim consults the resolver.
"""

from __future__ import annotations

from .host_work_words import team_offline
from .models import HostWork


def credential_missing(work) -> str:
    """'' when the credential this unit will spend resolves, else the sentence. On the desktop,
    work that would spend the team key while the hosted server is out of reach says that."""
    from . import execution, this_computer
    from .credresolve import team_unreachable

    # Whose workspace's keys: the project's, else (no project) its agent's, whichever is viewed.
    owner = work.project or execution.of_work(work).agent
    with this_computer.acting_for(owner):
        missing = _missing(work)
    name = team_unreachable(owner) if missing else ''
    return team_offline(name) if name else missing


def _missing(work) -> str:
    """'' when the credential this unit will spend resolves, else the sentence.

    D3: the project's own key, else its workspace's (`credresolve`), else the unit stays
    queued -- never a sibling project's key, never a box-wide one. A project on this computer
    spends the credential it CHOSE (`model_access`), handed over direct. An agent turn needs
    its own provider's login, not Anthropic's."""
    from . import setup_models

    project = work.project
    if work.kind == HostWork.Kind.AGENTS:
        from . import agents_box

        return agents_box.login_refusal(work)
    # The credential is setup's model's provider's (`setup_models`: the pick, else the writer's),
    # never Claude's by default: a project that builds with ChatGPT was left queued forever on
    # "Claude is not connected".
    if refused := setup_models.refusal(project):
        return refused
    chosen = setup_models.models_for(project)
    return setup_models.runs_on(project, chosen['provider'], chosen['model'])
