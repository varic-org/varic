"""Whether a queued unit holds the credential it will spend, asked by the claim.

Split from `host_work.py` (which calls it per candidate inside the claim lock): the question
is about keys, not about queues, and it is the one place a box claim consults the resolver.
"""

from __future__ import annotations

from . import local_box
from .host_work_words import NO_CREDENTIAL, team_offline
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
    from .credresolve import anthropic_key_for, subscription_token_for

    project = work.project
    if work.kind == HostWork.Kind.AGENTS:
        from . import agents_box

        return agents_box.login_refusal(work)
    # The credential is the writer's provider's (`setup_models`), never Claude's by default:
    # a project that builds with ChatGPT was left queued forever on "Claude is not connected".
    provider = setup_models.provider_of(project)
    if refused := setup_models.refusal(project):
        return refused
    if setup_models.is_server(provider):  # D5: stored and Test server passed; a box relays
        return setup_models.server_missing(project)
    if provider != 'anthropic':
        # The same rule wherever the project runs: it needs a key for that vendor. A box
        # under Varic's proxy is then handed a job token in the key's place, so the one extra
        # condition there is that the proxy carries that vendor at all.
        vendor = setup_models.VENDOR.get(provider, provider)
        if missing := setup_models.key_missing(project, provider):
            return missing
        if not local_box.runs_here(project) and not setup_models.reaches_a_box(provider):
            return (
                f"This project builds with {vendor}, which Varic's server proxy does not "
                'carry yet, so a worker cannot be handed a credential for it.'
            )
        return ''
    if local_box.runs_here(project):
        from . import api

        if api._spends_subscription(project):
            return '' if subscription_token_for(project) else local_box.NO_CREDENTIAL
    return '' if anthropic_key_for(project) else NO_CREDENTIAL
