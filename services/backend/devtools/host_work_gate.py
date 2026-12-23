"""Whether a queued unit holds the credential it will spend, asked by the claim.

Split from `host_work.py` (which calls it per candidate inside the claim lock): the question
is about keys, not about queues, and it is the one place a box claim consults the resolver.
"""

from __future__ import annotations

from .models import HostWork


def credential_missing(work) -> str:
    """'' when the credential this unit will spend resolves, else the sentence.

    D3: the project's own key, else its workspace's (`credresolve`), else the unit stays
    queued -- never a sibling project's key, never a box-wide one. A project on this computer
    spends the credential it CHOSE (`model_access`), handed over direct. An agent turn needs
    its own provider's login, not Anthropic's. A rulebook scan needs the model the project
    names for it, and off this computer the repository too (`rulebook_scan.waiting`)."""
    from . import setup_models

    project = work.project
    if work.kind == HostWork.Kind.AGENTS:
        from . import agents_box

        return agents_box.login_refusal(work)
    if work.kind == HostWork.Kind.RULEBOOK_SCAN:
        from . import rulebook_scan

        return rulebook_scan.waiting(work)
    # The credential is setup's model's provider's (`setup_models`: the pick, else the writer's),
    # never Claude's by default: a project that builds with ChatGPT was left queued forever on
    # "Claude is not connected".
    if refused := setup_models.refusal(project):
        return refused
    chosen = setup_models.models_for(project)
    return setup_models.runs_on(project, chosen['provider'], chosen['model'])
