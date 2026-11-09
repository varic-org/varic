"""A phrase naming WHICH credential a turn would spend, for use in a failure message.

PRESENCE WAS NEVER VALIDITY. `_resolve_anthropic_key` asks whether a key exists, never
whether it works — and it cannot, without spending a vendor round trip on every turn. So a
REVOKED key sails past the guard and dies at the vendor, surfacing Anthropic's own sentence:
"API key is invalid." True, and useless: identical whether the key came from the project's
own connection or from its workspace's. (There is no deployment-wide key: the server's
environment never pays for anyone.)

Since validity cannot be checked cheaply, this carries the other half — WHERE the key would
come from — to whoever reports the failure (`llm_core.providers.base.refuse_sdk`).

THIS IS A LABEL, AND IT NEVER RAISES. That is deliberate, and it is the whole reason this is
a separate function rather than a second return value from the resolver. The resolver is a
seam four test modules patch (`devtools.api._resolve_anthropic_key`); widening it to return a
tuple moved the call site off that seam and 400'd a route whose test patched it — the
attachment stream, caught by CI on this very branch. A string used only to decorate an error
must not be able to create one, so the resolution path is left exactly as it was and this
merely describes it.
"""

from ..credresolve import anthropic_key_for

#: How the project's own key reads inside a refusal sentence: a credential this project owns
#: and whoever hit the error can go and replace. There is no second rung: no deployment key
#: ever pays for a project (R577).
PROJECT_KEY_SOURCE = 'the {p} key this project has connected'


def anthropic_source(project) -> str:
    """The project's own Anthropic key as a phrase, '' when it holds none (that case never
    reaches a vendor refusal: the resolver raises its own clean 400 first). Never raises."""
    return PROJECT_KEY_SOURCE.format(p='Anthropic') if anthropic_key_for(project) else ''
