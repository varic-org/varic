"""One refusal, one wording: a cloud surface that can only EXECUTE Anthropic must
never spend the credential of a project pinned to another vendor.

The rule: codex means codex — using another key for anything is a security
hole. It is a CREDENTIAL guard, not a
model preference — which is why it fires even for a Claude model id, and why it is
a refusal rather than a re-resolution (re-resolving would hand a GPT id to the
Anthropic client, which fails deep and unreadably).

This module exists because the same paragraph was already written twice
(`agentbuilder.llm._resolve_agent_model`, `devtools.api.chat_modes._assert_chat_model`)
while other cloud paths that spend the same credential — the workflow classify node
and all four extract routes — had no gate at all. A copied gate is a gate that only
some paths get. There is one wording now, and the `surface` argument is the only
thing that varies.

It stays a LEAF (catalog-free, model-free, no devtools imports) so both the
`devtools` and `agentbuilder` apps can reach it without an import cycle.
"""

from ninja.errors import HttpError

from llm_core.providers.base import _who


def pin_for(project) -> str:
    """The project's explicit provider choice, '' when unpinned or absent.

    Mirrors `harness_resolve.connected_providers_for`'s read of the same column,
    but does NOT validate it against the catalog: an unknown pin is ignored for
    ROUTING (a typo must not route a run to a vendor nobody configured) while for
    SPENDING it is still the owner saying "not Anthropic", and that is exactly the
    signal this gate acts on.
    """
    return (getattr(project, 'provider_pin', '') or '').strip() if project is not None else ''


def anthropic_only_refusal(project, surface: str) -> str:
    """The refusal text for `surface`, or '' when this project may spend Anthropic.

    Kept under 200 characters on purpose. The number came from a filter —
    preview's SSE `_friendly`, which passed a ValueError/RuntimeError through to
    the user only below that length and otherwise showed "Something went wrong",
    which is not a refusal. That filter left with preview (2026-09-20) and nothing
    truncates today; the ceiling stays because every caller renders this sentence
    VERBATIM in a one-line surface — a 400 `detail` in the UI's error banner (chat,
    consul, extract) or a `NodeFailure` message on the run panel's failed node
    (both workflow surfaces). `test_provider_gate_cloud` asserts it per surface.
    """
    pin = pin_for(project)
    if not pin or pin == 'anthropic':
        return ''
    # ANTHROPIC IS THE SUBJECT, not `surface`, and that is the whole reason for the
    # phrasing. `f'{surface} runs on Anthropic only'` agrees with a singular caller and
    # two of the five are plural — "cloud workflow agent steps runs on Anthropic only".
    # This shape puts no verb after `surface` at all, so it cannot be wrong for either
    # count, and it costs exactly as many characters as the old one (198 at the longest
    # surface, 'cloud workflow classify steps', under the 200 ceiling — see the docstring).
    return (
        f'This project is set up for {_who(pin)}, and only Anthropic can run {surface} — '
        f'it would spend a credential this project was not set up with. '
        f'Use the desktop app, or unpin the project.'
    )


def executable_refusal(project, surface: str) -> str:
    """`anthropic_only_refusal`, minus the vendors this process can actually execute.

    The P3a thin loop (`llm_core.providers.vendor_complete`) lets a surface run a pinned vendor
    over HTTP once that vendor is in `enabled_providers()` (dark by default, lit only
    after a real-run proof). An entry point that has a vendor branch behind that
    roster gates HERE, so the refusal disappears exactly when the capability appears
    — and nowhere else. Surfaces with no vendor branch keep calling
    `assert_anthropic_only`, whose refusal never lifts.
    """
    from llm_core import vendor_complete

    pin = pin_for(project)
    if pin and pin in vendor_complete.enabled_providers():
        return ''
    return anthropic_only_refusal(project, surface)


def assert_executable(project, surface: str) -> None:
    """HTTP twin of `executable_refusal` — a pre-work 400, or nothing."""
    refusal = executable_refusal(project, surface)
    if refusal:
        raise HttpError(400, refusal)


def assert_anthropic_only(project, surface: str) -> None:
    """HTTP twin of the above: a pre-work 400 naming the pin, or nothing.

    400, never 402/403: the project is fine and the user did nothing wrong — the
    request asks this host to do something it has no honest way to do.
    """
    refusal = anthropic_only_refusal(project, surface)
    if refusal:
        raise HttpError(400, refusal)
