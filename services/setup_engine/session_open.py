"""Which live session a setup conversation runs on: the one its model's runner needs.

Split from `conversation.py` at the 500-line wall; `conversation.open_session` is still the
seam tests replace (nothing below it spends a model)."""

from __future__ import annotations

from setup_engine.agent_prompt import SYSTEM
from setup_engine.agent_prompt_vm import system_box
from setup_engine.llm import NO_MODEL, PlannerUnavailable

#: The catalog reads (list_files/read_file/grep_code) one message may make.
READ_CAP = 60

_CAP_MESSAGE = (
    'You have used all your reads for this message. Carry on with what you have seen, and '
    'when you finish, write the runbook and the setup-result block.'
)


def system_for(shell) -> str:
    """A worker's throwaway box gets its own instructions; this computer and a cage the rest."""
    plane = getattr(getattr(shell, 'machine', None), 'plane', '')
    return system_box() if plane == 'vm' else SYSTEM


def open_session(
    *,
    model,
    project_root,
    oauth_token,
    shell,
    on_status,
    on_round,
    on_tool,
    provider_keys=None,
    codex_auth='',
    base_urls=None,
    endpoint=None,
    cancel=None,
    window=None,
):
    """The live agent session, on whichever runner carries `model`.

    Claude is a live process handed the shell in-process. A codex model gets a
    `RunnerSession`: one CLI run per turn, the shell mounted as the runtime that owns its
    tools. A model on the project's own server, or on Gemini, gets the same session over
    Varic's own loop (`owned_runner`), dialled at `endpoint` or at the vendor. `provider_keys` is the project's own key for that
    provider and nothing else; `base_urls` is where that key is spent when it is a job token
    for Varic's proxy. `codex_auth` is a ChatGPT sign-in a codex model spends in its place."""
    from llm_core.catalog import model_catalog_gen as catalog

    if not model:
        raise PlannerUnavailable(NO_MODEL)
    dialect = catalog.dialect_for(model)
    if dialect == 'claude':
        from llm_core.harnesses.claude.session import ClaudeSession

        return ClaudeSession(
            system=system_for(shell),
            model=model,
            tool_call_cap=READ_CAP,
            cap_message=_CAP_MESSAGE,
            project_root=project_root,
            oauth_token=oauth_token or None,
            tools=['read_file', 'grep_code', 'list_files'],
            sources=shell,
            on_status=on_status,
            on_round=on_round,
            on_tool=on_tool,
        )
    from setup_engine.runner_session import RunnerSession

    if dialect == 'endpoint':
        from setup_engine.owned_runner import OwnedRunner

        runner = OwnedRunner(endpoint or {}, cancel=cancel)
        runner_for = lambda m: runner  # noqa: E731
    elif dialect == 'pi':
        from setup_engine.owned_runner import OwnedRunner

        provider = catalog.provider_for(model)
        runner = OwnedRunner(
            cancel=cancel,
            provider=provider,
            key=(provider_keys or {}).get(provider) or '',
            relay=(base_urls or {}).get(provider) or '',
            window=window,
        )
        runner_for = lambda m: runner  # noqa: E731
    elif dialect == 'codex':
        import types

        from llm_core.harnesses.claude.select import get_runner

        project = types.SimpleNamespace(
            provider_keys=dict(provider_keys or {}),
            codex_auth=codex_auth or '',
            # A box under Varic's proxy: the key above is a job token, good only there.
            base_urls=dict(base_urls or {}),
        )
        runner_for = lambda m: get_runner(project=project, model=m)  # noqa: E731
    else:
        raise PlannerUnavailable(
            f'Setup cannot run on {model} yet: nothing here carries its commands on that kind '
            'of model. Choose another model for this project, then try again.'
        )
    return RunnerSession(
        runner_for=runner_for,
        system=system_for(shell),
        model=model,
        tool_call_cap=READ_CAP,
        cap_message=_CAP_MESSAGE,
        project_root=project_root,
        shell=shell,
        on_status=on_status,
        on_round=on_round,
        window=(endpoint or {}).get('window') if dialect == 'endpoint' else window,
    )
