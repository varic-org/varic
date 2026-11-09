"""Where THIS call goes: the vendor's fixed address, or the server the project connected.

The join the `endpoint` credential was missing. A vendor that can be pointed at a host and a
place to store one were built separately and never met, so a connection that tested green
was never dialled by anything. This is the one resolver every surface asks, so that "which
server does this project's model live on" cannot be answered two ways.

TWO RULES, BOTH OF THEM THE POINT.

RE-JUDGED AT CALL TIME. `credentials_core.urlguard` vets an address on its way INTO storage,
against the plane the project was on THEN. A project saved on a laptop with
`http://localhost:11434` and later moved to the cloud plane carries a URL no cloud guard
ever saw, and a varic server dialling it is precisely the SSRF that guard exists to prevent.
Running the same guard here, against the plane the project runs on NOW, turns a one-time
gate into an invariant. It is free on the local branch — no lookup happens there, on purpose
(urlguard's own docstring says why) — and one resolver call on the cloud branch, which is
what it costs for the check to be real rather than remembered.

NO SILENT FALL-BACK. A project whose model belongs to its own server, whose connection is
gone or refused, gets a NAMED refusal with a sentence to act on. It must never quietly
complete somewhere else: `base._BASE_URLS` gives this vendor no default host exactly so that
cannot happen by accident, and an install-level `VARIC_ENDPOINT_BASE_URL` export must not
become one through the back door either — which is why a missing connection is refused HERE,
before the env fallback in `_base_url` can answer for it.

A CAPABILITY, NEVER A NAME. Which vendors are pointed at the project is read off the
registry row (`endpoint-target`), so this module names no vendor — the rule
test_registry_contract's AST walk enforces, and the reason a fifth vendor with its own
target needs nothing here.

VALUES, NEVER A PROJECT. `catalog/endpoint_rows.rows_from` already settled this for the
listing half — "each host reads its own shape and hands over names" — and the dialling
half owes the same split for the same reason. The orchestrator keeps the connection on
the project row (`endpoint_base_url` / `endpoint_token`); the cloud keeps it as
`base_url` / `auth_token` inside one encrypted blob on `ProjectCredential`. A resolver
that read attributes off "a project" therefore answered for exactly one plane and
silently resolved every cloud project to "no server connected" — storage with no reader,
one layer further in than the bug `rows_from` fixed. Three values cross; neither
spelling is this module's business.
"""

from .base import NO_SERVER_CONNECTED, SERVER_CANNOT_USE_TOOLS, VendorRefused, remember_server
from .registry import REGISTRY


def endpoint_target(base_url, token=''):
    """`(base_url, token)` when a server is connected, else None.

    The empty defaults are what make a store written before these fields existed read as
    "no connection" — the true answer — rather than an AttributeError inside the caller.
    """
    # `urlguard.canonical` IS the normalisation — the same function `base._base_url` runs on
    # the way to the wire and `urlguard.probe_url` runs on the way to the probe. This held a
    # hand-rolled `.strip().rstrip('/')` that agreed with those two until `canonical` learned
    # to absorb a trailing `/v1`; after that a stored `https://host/v1` was REMEMBERED here
    # under `.../v1` and READ BACK by `endpoint._wire` under `...`, so the connect's findings
    # — which wire the server speaks — were silently lost and an OpenAI-only box was dialled
    # on the Messages wire. A third rule for one stored string is exactly what this module's
    # docstring forbids; there is no third rule now.
    #
    # Lazy, inside the function, for the reason `_guard_refusal` below is: both packages are
    # plane-agnostic and neither drags the other in at import time.
    from credentials_core.urlguard import canonical

    base = canonical(base_url)
    if not base:
        return None
    return base, (token or '').strip()


def is_per_project(provider) -> bool:
    """Whether THIS vendor's address belongs to the project rather than to the install.

    The capability, never the name — same registry read `resolve` makes, exposed because a
    caller sometimes has to decide BEFORE it has a project: "the thread's model belongs to a
    vendor whose server is the user's own" is the question behind every refuse-rather-than-
    substitute rule, and answering it with `provider == 'endpoint'` is the dispatch table
    growing back (test_registry_contract's AST walk).

    An unknown provider is False — it has no per-project address, which is the true answer
    and leaves the refusal about unknown vendors to `vendor_complete`, where it already is.
    """
    row = REGISTRY.get(provider)
    return row is not None and row.can('endpoint-target')


def cannot_tool(tool_support) -> bool:
    """Did this server TELL US it cannot run a tooled turn?

    POSITIVE EVIDENCE ONLY, the rule `modelcaps` is built on, said about the server rather
    than about a model. The comparison is `== NO_TOOLS` and never `not tool_support`,
    because the two spellings of unknown — the probe's own word, and the empty string every
    connection stored before this field existed holds — must read as "we could not ask".
    Refusing on absence would take tools off every server anyone connected before this
    landed, with a sentence its owner cannot argue with.

    `credentials_core` is imported lazily and inside the function, exactly as
    `_guard_refusal` below does it and for the same reason: both packages are
    plane-agnostic, each ships wherever the other does, and neither drags the other in at
    import time. The vocabulary lives where the question is ASKED, so there is one spelling
    of `no-tools` in the tree and not two that agree today.
    """
    from credentials_core.serverprobe import NO_TOOLS

    return str(tool_support or '').strip() == NO_TOOLS


def resolve(
    provider,
    api_key,
    *,
    base_url='',
    token='',
    execution_mode='',
    tool_support='',
    window=None,
    wire='',
    accepts=(),
    needs_tools=False,
):
    """`(base_url, api_key)` for one call — the pair the caller already had for a vendor at
    a fixed address, the project's own server and its token for a vendor pointed at one.

    Surfaces call this immediately before `vendor_complete.complete` /
    `vendor_tools.tool_round`, passing the three values their own host spells its own way.
    Handing back the SAME key and a `base_url` of None is what keeps an
    anthropic/openai/google call byte-identical to the one that ran before this seam
    existed — the unchanged path is an assertion in the suite, not a hope.

    `window` rides in the same connection dict the callers spread here, and this function
    does not judge it: it is the caller's fact for `llm_core.budget`, accepted so the dict
    can carry it without a `TypeError` on the seam that fails loudly on unknown keys.
    `wire` and `accepts` are the connect's findings about the server; they are REMEMBERED
    against the resolved host (`base.remember_server`) for the vendor module to read.
    """
    # An unknown vendor is `vendor_complete`'s refusal to make, not this one's: two modules
    # refusing the same thing in different words teaches a reader to trust neither.
    if not is_per_project(provider):
        return None, api_key
    target = endpoint_target(base_url, token)
    if target is None:
        raise VendorRefused(provider, NO_SERVER_CONNECTED)
    resolved, resolved_token = target
    refusal = _guard_refusal(resolved, execution_mode)
    if refusal:
        raise VendorRefused(provider, refusal)
    remember_server(resolved, wire=wire or '', accepts=tuple(accepts or ()))
    # LAST of the three, and the order is what a person can act on: there is no point being
    # told what this server cannot do before being told there is no server. `needs_tools` is
    # the CALLER's fact — only it knows whether tools are going on the wire this time — and
    # it defaults False, so every tool-free turn on the same connection is untouched.
    if needs_tools and cannot_tool(tool_support):
        raise VendorRefused(provider, SERVER_CANNOT_USE_TOOLS)
    return resolved, resolved_token


def _guard_refusal(base_url, execution_mode):
    """The URL guard's sentence for this address ON THE PLANE THIS PROJECT RUNS ON, or None.

    `credentials_core` is imported lazily and inside the function, mirroring exactly what
    `credentials_core/validate.py` already does with `llm_core` in the other direction: both
    packages are plane-agnostic, each ships wherever the other does, and neither drags the
    other in at import time to stay that way.

    The plane is DERIVED through `kind_for` rather than compared here, so this reads the same
    local/cloud split the credential registry already owns and follows it if it moves. An
    EMPTY execution mode resolves to the cloud kind — the strict one — because a shape this
    code cannot place is the last thing that should be granted a private address.
    """
    from credentials_core import ENDPOINT, ENDPOINT_SERVER_LOCAL, kind_for, urlguard

    kind = kind_for(ENDPOINT, execution_mode or '')
    return urlguard.refuse(base_url, private_ok=kind == ENDPOINT_SERVER_LOCAL)
