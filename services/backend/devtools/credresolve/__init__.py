"""The cloud PROVIDER for `credentials_core` — the Django half of the credential seam.

Named `credresolve` and not `credentials` on purpose. `devtools/api/credentials.py` already
exists, and a second `credentials` in this tree walks straight into the sibling-import trap
the rulebook documents: inside a package, `from .x import y` reads the package's own `x`,
never the parent's. A distinct name costs one word and removes the whole class of bug.

`store.py` READS and `write.py` WRITES, and `write.py` imports the store's row ordering —
the one link between the halves, and a deliberate one: a writer that saves onto a row the
resolver would not pick reports success and changes nothing. Precedence itself lives in
`credentials_core.resolve` so the two planes cannot disagree about it, and nothing in this
package may import it back.
"""

from credentials_core import OWN_ONLY, POST_REVIEW

from .facade import (
    anthropic_key_for,
    github_token_for,
    has_github,
    resolved_anthropic,
    resolved_github,
    resolved_subscription,
    rungs,
    spends_own,
    subscription_token_for,
    workspace_of,
)
from .keys import (
    ANY_MODEL,
    PROJECT,
    WORKSPACE,
    ai_source,
    chatgpt_auth_for,
    chatgpt_holder,
    held_providers,
    holds_any_ai,
    holds_own,
    key_sources,
    model_access_of,
    model_key,
    model_keys,
    own_keys,
    own_server,
    pick_server,
    project_holding_ai,
    resolved_keys,
    server_for,
    servers_for,
    use_own_keys,
)
from .store import BOT_LABEL, DjangoCredentialStore, preferred_rows, scope_q
from .team import TEAM, anthropic_client, route_for, team_unreachable, team_workspace
from .write import (
    SUBSCRIPTION_FIELD,
    WRITABLE,
    clear_one_secret,
    clear_secret,
    write_secret,
)

#: `facade` is what read sites import and `write` is what the two writers import. `store` is
#: the half behind the facade and is exported for tests only — a read site reaching past the
#: facade is re-implementing precedence, which is the defect this package deletes.
__all__ = [
    'BOT_LABEL',
    'PROJECT',
    'TEAM',
    'anthropic_client',
    'key_sources',
    'route_for',
    'team_unreachable',
    'team_workspace',
    'ai_source',
    'held_providers',
    'holds_any_ai',
    'holds_own',
    'WORKSPACE',
    'chatgpt_auth_for',
    'chatgpt_holder',
    'model_access_of',
    'model_key',
    'model_keys',
    'own_server',
    'project_holding_ai',
    'resolved_keys',
    'rungs',
    'server_for',
    'pick_server',
    'servers_for',
    'ANY_MODEL',
    'own_keys',
    'spends_own',
    'use_own_keys',
    'scope_q',
    'workspace_of',
    'OWN_ONLY',
    'POST_REVIEW',
    'SUBSCRIPTION_FIELD',
    'WRITABLE',
    'DjangoCredentialStore',
    'anthropic_key_for',
    'clear_one_secret',
    'clear_secret',
    'github_token_for',
    'has_github',
    'preferred_rows',
    'resolved_anthropic',
    'resolved_github',
    'resolved_subscription',
    'subscription_token_for',
    'write_secret',
]
