"""GENERATED — DO NOT EDIT.

Source of truth: services/model_catalog.json. Regenerate every checked-in copy:
    python3 infra/scripts/gen_model_catalog.py
Drift between this file and the JSON fails the gate (--check).
Helper shapes ported from yc-software/qm
src/model/pi-models.ts (MIT). Pure stdlib.
"""
import re

#: The RESERVED id namespace for a server the user runs. It is a namespace and not a
#: catalog row because the whole premise of that vendor is that its models are unknown
#: at build time: `endpoint/qwen3:8b` names a model on SOMEONE'S box, and this file is
#: generated from a checked-in JSON. So the three shape functions below route it by its
#: PREFIX, and the per-project rows that make it selectable are appended at the API layer
#: (`devtools/api/models_catalog.py`, via `llm_core.endpoint_rows`) where a project is in scope.
#: Nothing may write rows for it here — this module is byte-identical across two trees
#: and `--check` compares them, so a stateful catalog would fail the build on the next
#: machine.
ENDPOINT_PROVIDER = 'endpoint'
ENDPOINT_PREFIX = ENDPOINT_PROVIDER + '/'

#: Id namespaces RESERVED for a gateway, {provider: dialect} (the JSON's `namespaces`). Like
#: `endpoint` it has no rows here, its models being the gateway's own list, so `typed` routes
#: its ids by PREFIX; unlike `endpoint` the prefix comes off for the vendor (`vendor_model`).
NAMESPACES = {'openrouter': 'pi'}
NAMESPACE_ID = '[!-.0-~]+/[!-~]+'  # what follows the prefix: `<vendor>/<model>`, visible ASCII

MODEL_CATALOG = [
    {
        "id": "claude-fable-5-2",
        "name": "Fable 5.2",
        "provider": "anthropic",
        "dialect": "claude",
        "capabilities": [
            "images",
            "thinking-always"
        ],
        "reasoning_levels": [
            "low",
            "medium",
            "high",
            "xhigh",
            "max"
        ],
        "default_reasoning_level": "high",
        "context_window": 1000000,
        "aliases": [
            "fable"
        ],
        "selectable": True,
        "auxiliary": False,
        "tier": "frontier"
    },
    {
        "id": "claude-opus-5-6",
        "name": "Opus 5.6",
        "provider": "anthropic",
        "dialect": "claude",
        "capabilities": [
            "images",
            "fast-mode",
            "thinking-always"
        ],
        "reasoning_levels": [
            "low",
            "medium",
            "high",
            "xhigh",
            "max"
        ],
        "default_reasoning_level": "medium",
        "context_window": 1000000,
        "aliases": [
            "opus"
        ],
        "selectable": True,
        "auxiliary": False,
        "default": True,
        "tier": "best"
    },
    {
        "id": "claude-sonnet-5-6",
        "name": "Sonnet 5.6",
        "provider": "anthropic",
        "dialect": "claude",
        "capabilities": [
            "images",
            "thinking-always"
        ],
        "reasoning_levels": [
            "low",
            "medium",
            "high",
            "xhigh",
            "max"
        ],
        "default_reasoning_level": "medium",
        "context_window": 1000000,
        "aliases": [
            "sonnet"
        ],
        "selectable": True,
        "auxiliary": False,
        "tier": "mid"
    },
    {
        "id": "claude-haiku-5-5",
        "name": "Haiku 5.5",
        "provider": "anthropic",
        "dialect": "claude",
        "capabilities": [
            "images",
            "thinking-always"
        ],
        "reasoning_levels": [
            "low",
            "medium",
            "high",
            "xhigh",
            "max"
        ],
        "default_reasoning_level": "medium",
        "context_window": 1000000,
        "aliases": [
            "haiku"
        ],
        "selectable": True,
        "auxiliary": True,
        "tier": "cheap"
    },
    {
        "id": "gpt-6.3-astra",
        "name": "GPT-6.3 Astra",
        "provider": "openai",
        "dialect": "codex",
        "capabilities": [
            "images"
        ],
        "reasoning_levels": [
            "low",
            "medium",
            "high",
            "xhigh",
            "max"
        ],
        "default_reasoning_level": "medium",
        "context_window": 1050000,
        "aliases": [],
        "selectable": True,
        "auxiliary": False,
        "pricing": {
            "input": 8.0,
            "output": 40.0,
            "cache_read": 0.4,
            "cache_write": 0.0
        },
        "tier": "frontier"
    },
    {
        "id": "gpt-6.2-sol",
        "name": "GPT-6.2 Sol",
        "provider": "openai",
        "dialect": "codex",
        "capabilities": [
            "images"
        ],
        "reasoning_levels": [
            "low",
            "medium",
            "high",
            "xhigh",
            "max"
        ],
        "default_reasoning_level": "medium",
        "context_window": 1050000,
        "aliases": [],
        "selectable": True,
        "auxiliary": False,
        "pricing": {
            "input": 2.0,
            "output": 10.0,
            "cache_read": 0.1,
            "cache_write": 0.0
        },
        "default": True,
        "tier": "best"
    },
    {
        "id": "gpt-6.1-terra",
        "name": "GPT-6.1 Terra",
        "provider": "openai",
        "dialect": "codex",
        "capabilities": [
            "images"
        ],
        "reasoning_levels": [
            "none",
            "low",
            "medium",
            "high",
            "xhigh",
            "max"
        ],
        "default_reasoning_level": "medium",
        "context_window": 1050000,
        "aliases": [],
        "selectable": True,
        "auxiliary": False,
        "pricing": {
            "input": 1.0,
            "output": 5.0,
            "cache_read": 0.05,
            "cache_write": 0.0
        },
        "tier": "mid"
    },
    {
        "id": "gpt-6-luna",
        "name": "GPT-6 Luna",
        "provider": "openai",
        "dialect": "codex",
        "capabilities": [
            "images"
        ],
        "reasoning_levels": [
            "none",
            "low",
            "medium",
            "high",
            "xhigh",
            "max"
        ],
        "default_reasoning_level": "medium",
        "context_window": 1050000,
        "aliases": [],
        "selectable": True,
        "auxiliary": True,
        "pricing": {
            "input": 0.1,
            "output": 0.5,
            "cache_read": 0.01,
            "cache_write": 0.0
        },
        "tier": "cheap"
    },
    {
        "id": "gemini-4-carbon",
        "name": "Gemini 4 Carbon",
        "provider": "google",
        "dialect": "pi",
        "capabilities": [
            "images"
        ],
        "context_window": 1000000,
        "aliases": [],
        "selectable": True,
        "auxiliary": False,
        "pricing": {
            "input": 4.0,
            "output": 20.0,
            "cache_read": 0.2,
            "cache_write": 0.0
        },
        "tier": "frontier"
    },
    {
        "id": "gemini-4-neon",
        "name": "Gemini 4 Neon",
        "provider": "google",
        "dialect": "pi",
        "capabilities": [
            "images"
        ],
        "context_window": 1000000,
        "aliases": [],
        "selectable": True,
        "auxiliary": False,
        "pricing": {
            "input": 3.0,
            "output": 15.0,
            "cache_read": 0.15,
            "cache_write": 0.0
        },
        "tier": "best"
    },
    {
        "id": "gemini-4-hydrogen",
        "name": "Gemini 4 Hydrogen",
        "provider": "google",
        "dialect": "pi",
        "capabilities": [
            "images"
        ],
        "context_window": 1000000,
        "aliases": [],
        "selectable": True,
        "auxiliary": False,
        "pricing": {
            "input": 1.5,
            "output": 7.5,
            "cache_read": 0.075,
            "cache_write": 0.0
        },
        "default": True,
        "tier": "mid"
    },
    {
        "id": "gemini-helium",
        "name": "Gemini Helium",
        "provider": "google",
        "dialect": "pi",
        "capabilities": [
            "images"
        ],
        "context_window": 1000000,
        "aliases": [],
        "selectable": True,
        "auxiliary": False,
        "pricing": {
            "input": 1.5,
            "output": 7.5,
            "cache_read": 0.075,
            "cache_write": 0.0
        },
        "tier": "mid"
    },
    {
        "id": "gemini-3.8-flash",
        "name": "Gemini 3.8 Flash",
        "provider": "google",
        "dialect": "pi",
        "capabilities": [
            "images"
        ],
        "context_window": 1000000,
        "aliases": [],
        "selectable": True,
        "auxiliary": False,
        "pricing": {
            "input": 1.5,
            "output": 7.5,
            "cache_read": 0.15,
            "cache_write": 0.0
        },
        "tier": "mid"
    },
    {
        "id": "gemini-3.5-flash-lite",
        "name": "Gemini 3.5 Flash Lite",
        "provider": "google",
        "dialect": "pi",
        "capabilities": [
            "images"
        ],
        "context_window": 1000000,
        "aliases": [],
        "selectable": True,
        "auxiliary": True,
        "pricing": {
            "input": 0.3,
            "output": 2.5,
            "cache_read": 0.03,
            "cache_write": 0.0
        },
        "tier": "cheap"
    }
]

_BY_ID = {m['id']: m for m in MODEL_CATALOG}

MODEL_IDS = frozenset(_BY_ID)

SELECTABLE = [m for m in MODEL_CATALOG if m['selectable']]

#: A model id TYPED in the picker ("Use a model ID…") is stored as `<provider>/<id>`, the way
#: `endpoint/<name>` names a model on the user's server: the vendor is stated, never guessed.
#: A prefix is a catalog vendor or a reserved namespace, and the id is everything after the
#: FIRST slash: `anthropic/claude-x` is Anthropic's `claude-x`, `<namespace>/anthropic/claude-x`
#: the gateway's `anthropic/claude-x`. A slashed id with any other head (`meta-llama/x`) names
#: no vendor and is no typed id, and a catalog id is always itself.
_PROVIDER_DIALECT = dict(NAMESPACES)
for _m in MODEL_CATALOG:
    _PROVIDER_DIALECT.setdefault(_m['provider'], _m['dialect'])


def typed(model_id):
    """(provider, the vendor's own id) for a typed `<provider>/<id>`, else None."""
    if not model_id or model_id in _BY_ID:
        return None
    head, sep, tail = model_id.partition('/')
    if head in NAMESPACES:
        return (head, tail) if re.fullmatch(NAMESPACE_ID, tail) else None
    return (head, tail) if sep and head in _PROVIDER_DIALECT and tail.strip() else None


def vendor_model(model_id):
    """The id the vendor itself knows: a typed id's provider prefix taken off."""
    t = typed(model_id)
    return t[1] if t else model_id


def model_name(model_id):
    row = _BY_ID.get(model_id)
    return row['name'] if row else model_id


def aliases():
    """{alias: model_id} — the workflow coding nodes' short-name map."""
    out = {}
    for m in MODEL_CATALOG:
        for a in m.get('aliases', ()):
            out[a] = m['id']
    return out


def auxiliary_model(provider):
    """The cheap same-provider model for side work (classification, distill).
    Ported from qm's auxiliaryModelForProvider."""
    for m in MODEL_CATALOG:
        if m.get('auxiliary') and m['provider'] == provider:
            return m['id']
    return None


def pricing(model_id):
    """$/MTok dict for dialects that report no dollar cost (codex), else None."""
    return (_BY_ID.get(model_id) or {}).get('pricing')


def reasoning_levels(model_id):
    """The model's per-call effort ladder, weakest->strongest, exactly as its
    runtime flag accepts the values (codex: model_reasoning_effort; claude:
    --effort / SDK effort). [] when no runtime knob exists — the picker then
    draws no thinking row and a write refuses an effort for it (the control
    exists only where a flag can deliver it)."""
    return list((_BY_ID.get(model_id) or {}).get('reasoning_levels') or ())


def capabilities(model_id):
    """Model-level capability flags ('images', 'fast-mode', 'thinking-toggle').
    [] for unknown ids — probing a capability on an uncataloged model must read
    as "does not have it", never crash."""
    return list((_BY_ID.get(model_id) or {}).get('capabilities') or ())


def default_reasoning_level(model_id):
    """The level the model runs on when NO effort is armed — the picker's
    '({Provider} default)' card marker. None = vendor default unknown, no
    marker. Informational only; never sent on the wire."""
    return (_BY_ID.get(model_id) or {}).get('default_reasoning_level')


def models_for_provider(provider):
    """Selectable models of one provider, catalog order (best-first by convention)."""
    return [m for m in MODEL_CATALOG if m['selectable'] and m['provider'] == provider]


def providers():
    """Distinct providers in catalog order — the picker's left-hand rail."""
    out = []
    for m in MODEL_CATALOG:
        if m['selectable'] and m['provider'] not in out:
            out.append(m['provider'])
    return out


def provider_pin_error(pin):
    """Why this `provider_pin` cannot be stored, or None when it can. '' = infer from
    credentials and is always storable. Both planes call this, so the two cannot come to
    different conclusions about which pins are legal.

    THE RULE, which is absolute: a pin is storable only if a GATE READS IT. Every
    reader (`devtools/provider_gate`, `devtools/vendor_route.elect`) filters the pin through `providers()` and drops whatever it
    does not recognise. A pin outside that list is therefore not a preference at all — it
    is credential inference wearing one, spending whichever other vendor key the project
    holds, silently. Storing such a pin is strictly worse than refusing it.

    `endpoint` gets its OWN refusal rather than the typo sentence, because it is a real
    vendor whose models simply live on the user's box instead of in this file: "unknown
    provider" would be a lie, and the cure it implies (fix your spelling) is the wrong
    one. Nothing is lost by refusing it — a connected server's models reach the picker
    through the per-project catalog overlay
    (`devtools/api/models_catalog.py`), which is a different mechanism and
    does not consult the pin.

    WHAT WOULD HAVE TO BE TRUE TO ACCEPT IT (the pin is the natural way to say "this
    project runs on my server only", so someone will want this): every resolver above
    understands an `endpoint` pin — and it cannot mean "a tier on my box", because
    `model_for_tier` has no ladder for a server with two unrelated open models — AND each
    downstream lane refuses loudly, by name, when the project has no connected server,
    never falling back to another vendor. Until that exists, this function is the door
    and the door is shut."""
    pin = (pin or '').strip()
    if not pin or pin in providers():
        return None
    if pin == ENDPOINT_PROVIDER:
        return (
            'A project cannot be pinned to your own server. Connect the server under '
            'Models and pick one of its models in the picker — the pin names a vendor '
            'from the built-in catalog, which never lists a model on your box.'
        )
    if pin in NAMESPACES:
        return (
            f'A project cannot be pinned to {pin}. The pin names a vendor from the built-in '
            f'catalog, which never lists a model {pin} routes.'
        )
    return (
        f'Unknown provider: {pin!r} — valid values: '
        f"{', '.join(providers())}, or '' to infer from credentials"
    )


# Which provider wins when more than one is connected: if both, Claude by
# default — Anthropic is the default everywhere, and
# a second provider only becomes the default when it is the ONLY one connected.
# google is ranked explicitly rather than left to the unranked fallback loop, so
# precedence stays a stated decision instead of an artifact of catalog order.
PROVIDER_PREFERENCE = ('anthropic', 'openai', 'google')


def default_model(connected_providers=None):
    """The model a new project/chat starts on, given what the user has connected.

    - Anthropic connected            -> its first selectable model (Claude wins)
    - only OpenAI connected          -> its first selectable model
    - both connected                 -> Anthropic (the preference order above)
    - nothing connected / unknown    -> None. No vendor is anyone's default: a project
      that connected nothing has selected nothing, and the caller says so.
    Returns a model id or None."""
    def _pick(provider):
        rows = models_for_provider(provider)
        if not rows:
            return None
        # An explicit `default: true` row wins; otherwise the first selectable
        # one. The flag exists so inserting a more capable model at the top of
        # the list never silently changes what new projects start on.
        return next((r['id'] for r in rows if r.get('default')), rows[0]['id'])

    connected = list(connected_providers or ())
    for provider in PROVIDER_PREFERENCE:
        if provider in connected:
            picked = _pick(provider)
            if picked:
                return picked
    for provider in connected:                     # a provider we don't rank yet
        picked = _pick(provider)
        if picked:
            return picked
    return None


# What each internal ROLE needs from a model. Roles exist so a call site can ask for
# a capability ("something cheap that returns JSON") instead of naming a vendor's
# model — which is exactly how a Codex-only project ended up running Claude
# constants buried in preview.py and the scan.
# Each role names a TIER, never a vendor. The tier is what today's hardcoded
# literals ALREADY were, so resolving through the catalog reproduces them exactly:
#   classifier -> cheap : GATE_MODEL / CHAT_MODEL_DEFAULT were haiku
#   fidelity   -> mid   : PREVIEW_MODEL / EXTRACTION_MODEL were sonnet
#   scan       -> mid   : SCAN_MODEL was sonnet
# An earlier cut of this table said only cheap-vs-not, which sent every non-cheap
# role to default_model() — i.e. OPUS. That would have moved fidelity, scan and
# extraction from Sonnet to Opus on every Anthropic project as a side effect of a
# routing refactor: a real spend change nobody asked for, and precisely the kind of
# silent move preview.py:106-110 was written to forbid. Tiers keep Claude byte-for-
# byte identical while giving every other vendor a defined peer.
ROLE_NEEDS = {
    'classifier': {'tier': 'cheap'},  # text in, JSON out: fixtures, routing, gates
    'fidelity':   {'tier': 'mid'},    # twin extraction, code edits
    'scan':       {'tier': 'mid'},    # reads a whole repo
    'worker':     {'tier': 'mid'},
    'review':     {'tier': 'mid'},
    # The setup agent: it reads a repo, runs it and fixes what breaks. 'mid', not 'cheap':
    # on the cheap model it looped on restarts, set SECRET_KEY where it was told
    # DJANGO_SECRET_KEY, and passed its own run on a page anyone can open (2026-10-08, five
    # live runs on one Django + Next.js repo).
    'setup':      {'tier': 'mid'},
    # The PR-review agent a user configures in the workflow builder. 'best', not
    # 'review': this one is the product's visible output on someone's pull request,
    # and a weak reviewer that misses findings is worse than no reviewer — measured,
    # not assumed (FB-16: every review ran on the cheap default and the same PR gave
    # 0 findings one run and 3 the next). Distinct from the 'review' role above,
    # which serves the runner's internal reviewer and must stay at 'mid' — moving
    # THAT is the silent fleet-wide spend change this whole tier scheme forbids.
    'pr_review_agent': {'tier': 'best'},
}


def model_for_tier(tier, provider):
    """A provider's model at a TIER — 'cheap' | 'mid' | 'best'.

    Tiers are what make one request serve every vendor: Varic's own calls say "cheap" or
    "mid", and the catalog says what that means for the provider of the project's model.
    Adding a vendor stays a JSON row: no new constants.

    cheap = the provider's auxiliary model (side work must not burn the frontier one)
    best  = what a new project on that provider starts on
    mid   = the row between them, falling back to `best` for a provider with only two
    """
    rows = models_for_provider(provider)
    if not rows:
        return None
    match = [m['id'] for m in rows if m.get('tier') == tier]
    if match:
        return match[0]
    # No row at that tier for this provider — fall back rather than guess from list
    # ORDER, which put a frontier model in the 'mid' slot and would have silently
    # upgraded every reviewer.
    if tier == 'cheap':
        return auxiliary_model(provider) or rows[-1]['id']
    return default_model([provider])


def model_for(role, connected_providers=None):
    """The model for an internal ROLE, given what the project has connected.

    A project connected only to OpenAI must never be handed an Anthropic model id.
    Cheap roles resolve to that provider's auxiliary model so a classifier does not
    burn a frontier model. With nothing connected there is no model: None."""
    known = set(providers())
    chosen_providers = [p for p in (connected_providers or []) if p in known]
    # default_model owns the precedence rule (Claude wins when both are connected).
    chosen = default_model(chosen_providers)
    if chosen is None:
        return None
    provider = _BY_ID[chosen]['provider']
    tier = ROLE_NEEDS.get(role, {}).get('tier')
    if not tier:
        return chosen
    # The tier is authoritative; `chosen` only decided WHICH provider answers.
    return model_for_tier(tier, provider) or chosen


def dialect_for(model_id):
    """WHICH runtime executes this model — the dispatch side of the matrix above.

    A cataloged row answers directly (routing policy lives in DATA, per D7/D10).
    An uncataloged id routes by vendor shape ONLY to a vendor runtime; anything
    else falls back to the Claude default rather than the generic runtime, so a
    typo'd or unknown model fails the way it does today instead of being sent to
    a CLI that may not be installed. A hosted vendor's row on pi says `dialect: pi`;
    a typed `<provider>/<id>` routes by that provider's rows.

    `endpoint` IS A DIALECT, not a flavour of `claude`, and the reserved namespace is
    what says so. The others are CLI shapes — a subprocess, an argv, a binary that
    must be installed. This one is raw HTTP to a host the project named, with no CLI
    anywhere, so it cannot borrow the claude lane: falling back to 'claude' here is what
    sent `endpoint/qwen3:8b` to `_AgentSDKRunner`, whose `_sdk_env` sets no
    ANTHROPIC_BASE_URL — i.e. a post to api.anthropic.com carrying a model it has never
    heard of, on the user's Anthropic credential. That is the wrong-vendor spend shape
    `bcc1e0ac` reverted, and naming the dialect is what closes the door rather than
    papering over it."""
    row = _BY_ID.get(model_id)
    if row is not None:
        return row['dialect']
    if model_id and model_id.startswith(ENDPOINT_PREFIX):
        return 'endpoint'
    if t := typed(model_id):
        return _PROVIDER_DIALECT[t[0]]
    if model_id and supported_by_runtime(model_id, 'codex'):
        return 'codex'
    return 'claude'


def provider_for(model_id):
    """WHICH VENDOR owns this model — the credential side of the matrix, and the
    twin of dialect_for above.

    Deliberately NOT derivable from the dialect. A dialect is a CLI SHAPE, and
    several vendors can share one: `pi` runs Gemini and the project's own server both. Deriving
    a provider by scanning for the first row carrying a dialect therefore answers
    with whichever vendor happens to sit first in the catalog — a wrong-vendor
    run, which is the single thing provider_pin exists to prevent. The row already
    carries `provider`; read it.

    An uncataloged id has no vendor to name and returns None. Callers decide what
    that means rather than being handed a plausible guess — an unknown id must not
    silently acquire Anthropic's credential.

    THE ONE EXCEPTION IS A RESERVED NAMESPACE, and it weakens neither rule above. It is
    not a dialect scan: nothing here reads a row's `dialect` to guess a vendor, so the
    several-vendors-share-one-CLI problem is untouched. And it is not a guess about an
    unknown id: `endpoint/` is a namespace this repo RESERVES and only its own connect
    route ever mints into, so the id does not merely look like that vendor's — it can
    belong to no other. The guess this docstring forbids is answering for an id whose
    vendor was never stated; here the vendor is stated, in the id, by us. An id outside
    the namespace still returns None, unchanged. A typed `<provider>/<id>` states its vendor
    the same way (`typed`)."""
    row = _BY_ID.get(model_id)
    if row is not None:
        return row['provider']
    if model_id and model_id.startswith(ENDPOINT_PREFIX):
        return 'endpoint'
    t = typed(model_id)
    return t[0] if t else None


def supported_by_runtime(model_id, runtime_id):
    """The runtime x model matrix in ONE function (port of qm's
    runtime matrix). A cataloged row routes by its dialect — one model,
    one runtime, so routing policy lives in DATA (revised D10). Uncataloged ids:
    the vendor runtimes accept only their own vendor's id shapes."""
    row = _BY_ID.get(model_id)
    if row is not None:
        return row['dialect'] == runtime_id
    if not model_id:
        return False
    # The reserved namespace answers FIRST, and it answers for every runtime: only the
    # `endpoint` runtime reaches a host the project named, so claiming one of these ids
    # for a CLI is claiming a binary can dial a server it was never told about.
    if model_id.startswith(ENDPOINT_PREFIX):
        return runtime_id == 'endpoint'
    if t := typed(model_id):
        return _PROVIDER_DIALECT[t[0]] == runtime_id
    if runtime_id == 'endpoint':
        return False
    if runtime_id == 'claude':
        return model_id.startswith('claude-')
    if runtime_id == 'codex':
        return bool(re.match(r'(?:gpt-|o\d|codex|openai/)', model_id, re.IGNORECASE))
    return False
