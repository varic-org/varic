"""Which vendors exist, and which of them run on Varic's own HTTP loop.

The ONLY place a vendor name maps to code. Consumers resolve by key and never import
a vendor module directly — that indirection is what lets a provider be added, or
swapped, without touching a call site.
"""

from typing import NamedTuple

from . import anthropic as _anthropic
from . import endpoint as _endpoint
from . import google as _google
from . import openai as _openai
from . import openrouter as _openrouter
from .base import _BASE_URLS


class Provider(NamedTuple):
    """One vendor's two entry points, plus what it can be asked to do.

    `capabilities` is an OPEN vocabulary and `can()` answers False for anything it has
    not heard of, so a new capability can be introduced by the surface that needs it
    without every provider being edited first. Absent means unsupported — never a stub
    that raises, and never an `if provider == ...` at a call site.
    """

    complete: object
    tool_round: object
    capabilities: frozenset

    def can(self, capability):
        return capability in self.capabilities


#: The ONE vendor->code mapping. Adding a vendor is this row plus its module.
REGISTRY = {
    # tool-effort — a TOOL ROUND on this wire renders the surface's effort. Declared only
    # where it is wired: openai's tool rounds run reasoning-off (`openai._round_openai`) and
    # google's render nothing, so a surface that always offers tools (chat) reads this to
    # know whether an effort control would do anything.
    'anthropic': Provider(
        _anthropic._complete_anthropic,
        _anthropic._round_anthropic,
        frozenset({'tools', 'images', 'json-schema', 'tool-effort'}),
    ),
    'openai': Provider(
        _openai._complete_openai,
        _openai._round_openai,
        frozenset({'tools', 'images', 'json-schema', 'reasoning-effort'}),
    ),
    'google': Provider(
        _google._complete_google,
        _google._round_google,
        frozenset({'tools', 'images', 'json-schema', 'thought-signatures'}),
    ),
    # A server the USER runs. Two capabilities no hosted vendor needs, both here so the
    # difference is declared data rather than an `if provider == ...` somewhere:
    #   endpoint-target — the URL comes from the project, not from base.py's table, so a
    #     surface that must collect one knows to ask instead of assuming a host exists.
    #   keyless — this vendor may complete with NO credential at all. A llama-server
    #     started without --api-key is the common case, and the shared "no credential
    #     connected" refusal must not fire on it.
    'endpoint': Provider(
        _endpoint._complete_endpoint,
        _endpoint._round_endpoint,
        frozenset({'tools', 'images', 'json-schema', 'endpoint-target', 'keyless', 'tool-effort'}),
    ),
    # A gateway at a fixed address. No effort capability on either leg: no reasoning level
    # is sent (`openrouter.py`), so a surface that reads these rows draws no dial for it.
    'openrouter': Provider(
        _openrouter._complete_openrouter,
        _openrouter._round_openrouter,
        frozenset({'tools', 'images'}),
    ),
}

PROVIDERS = frozenset(_BASE_URLS)


#: The vendors a surface completes against over Varic's own HTTP loop: every registered
#: vendor but Anthropic, whose turns run on its own client. Always on -- no switch: a
#: vendor added to `REGISTRY` is served on every surface the moment it lands.
HTTP_VENDORS = PROVIDERS - {'anthropic'}
