"""The one card a laptop run asks before it reads a private registry's login (R439).

The sandbox hides `~/.npmrc`, `~/.pypirc`, `~/.docker/config.json` (`setup_core.registry`). When
the project's own files name a private registry, the card goes up before its first install; when
an install fails for want of a login (`diagnose` class `registry_auth`), after it. Either way it
is secret-class: asked in Auto too, once per tool per run, and a yes lets later commands READ
that tool's files only (`LocalMachine.logins`). A box has no such files: nothing is asked there,
and the diagnosis alone tells the agent it is blocked.
"""

from __future__ import annotations

from setup_core import registry
from setup_engine.inbox import _yes

ALLOW, DONT = 'Allow', 'Don’t'


def _laptop(shell) -> bool:
    m = shell.machine
    return (
        shell._inbox is not None
        and getattr(m, 'sandboxed', False)
        and not getattr(m, 'disposable', False)
        and hasattr(m, 'logins')
    )


def sync(shell) -> None:
    """Hand the machine the logins granted so far, a late yes included."""
    if _laptop(shell):
        granted = (registry.tool_of_key(k) for k in shell._inbox.approved)
        shell.machine.logins = frozenset(t for t in granted if t)


def _offer(shell, tool: str, why: str, strong: bool, *, upfront: bool) -> str:
    inbox = shell._inbox
    k = registry.key(tool)
    if k in inbox.refused_keys:
        return '\n\n' + registry.refused(tool)
    files = registry.present(shell.machine.env.get('HOME', ''), tool)
    if not files:
        return (
            f'\n\nThere is no {tool} registry login on this Mac to use. Stop retrying installs '
            f'of the private package and put "{registry.BLOCKED}" in blocked_by.'
        )
    value = inbox.ask(
        registry.question(tool, files),
        options=(ALLOW, DONT),
        recommended='yes' if strong else '',
        kind='permission',
        name=k,
        key=k,
        why=why,
    )
    if value is None:
        return (
            f'\n\nvaric asked them whether setup may use their {tool} registry login; no answer '
            'yet. Do not retry the install until the answer arrives as a message.'
        )
    if _yes(value):
        sync(shell)
        if upfront:
            return f'\n\nThey let setup read their {tool} registry login for this run.'
        return '\n\n' + registry.allowed(tool)
    return '\n\n' + registry.refused(tool)


def before(shell, argv: list) -> str:
    """Before a command runs: the logins granted so far, and the card when this is an install
    the project's own files say needs a private registry."""
    sync(shell)
    if not _laptop(shell) or not registry.is_install(argv):
        return ''
    tool = registry.tool_of(argv)
    k = registry.key(tool)
    if not tool or k in shell._inbox.approved or k in shell._inbox.refused_keys:
        return ''
    need = registry.project_needs(shell.root).get(tool)
    if not need or not registry.present(shell.machine.env.get('HOME', ''), tool):
        return ''
    return _offer(shell, tool, need, True, upfront=True)


def after(shell, diag: dict | None) -> str:
    """After a failed install whose cause is a registry login: the card, or what the answer
    already given means."""
    if not diag or diag.get('cls') != 'registry_auth' or not _laptop(shell):
        return ''
    tool = diag['tool']
    if registry.key(tool) in shell._inbox.approved:
        return (
            f'\n\nIt failed WITH their {tool} registry login: the registry refused it. Stop '
            'retrying and put "your private registry login was refused" in blocked_by.'
        )
    return _offer(shell, tool, diag['message'], bool(diag.get('strong')), upfront=False)
