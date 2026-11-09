"""The definition half of the credential seam: what a store must answer, and what a
resolution IS once it has answered.

Nothing here knows a plane. A `Connection` row is a Django model on cloud and a sqlite row
on desktop, and neither may cross this line — the moment it does, `resolve.py` becomes
untestable without a database and the package stops being shared code. So a store hands
back `ConnectionView`s: plain frozen values a test can construct in one line.

The store surface is deliberately TWO methods. Anything wider (a "get the project's github
token" convenience) would let a caller re-implement precedence on its own, which is the
defect this package exists to delete — four chains with three different winners.
"""

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class ConnectionView:
    """One credential-bearing identity a project may act as, stripped of its host row.

    `shared` marks an identity the plane OFFERS but the project does not own — today only
    the varic-bot GitHub token that lives in server settings rather than in any table.

    It is an explicit flag and NOT `id is None`, which is what this originally said. A
    row-less view is not the same thing as a shared one: while `ProjectCredential` is being
    retired the cloud store also surfaces the project's OWN legacy secret, which has no
    connection row either. Under the old convention the resolver could not tell those two
    apart, and mistaking the legacy identity for the bot is precisely the "posted under a
    name the user did not choose" failure R92 exists to prevent. `id` still answers a
    different question — whether a step can name this identity explicitly.
    """

    id: str | None
    integration: str
    name: str = ''
    #: Ambient rather than the project's own. Only rung 2 of `resolve` ever selects one.
    shared: bool = False
    #: Non-secret connection metadata (`repo`, host, …). Never a secret — those come back
    #: only from `CredentialStore.secret`, so a view is safe to log or return over the wire.
    public_config: dict = field(default_factory=dict)
    #: Whether this identity may be SPENT. A SECOND AXIS, not another state: a turned-off
    #: connection is still perfectly valid, and folding "off" into the state vocabulary would
    #: make turning it back on mean "turn it on and find out".
    #:
    #: `resolve` drops a disabled view before any rung reads it — including rung 1, the
    #: connection a step named explicitly. If the only thing stopping a run from spending a
    #: turned-off connection were that the UI does not offer it, turn-off would be a lie.
    #:
    #: DEFAULTS TRUE, matching the column default on both planes, so a row-less identity (the
    #: shared bot, the keychain subscription) is spendable without every construction site
    #: saying so. There is nothing to turn off on an identity with no row.
    enabled: bool = True


@dataclass(frozen=True)
class Resolved:
    """The answer: one secret, and enough provenance to SAY who acted.

    `source_label` exists because a review carries a name — R92's ruling is that the user
    must be able to see which identity posted, not infer it. `connection_id` is None for any
    identity with no row behind it — a shared one, or a legacy secret still living in the
    store this consolidation is retiring.
    """

    value: str
    integration: str
    kind: str
    source_label: str
    connection_id: str | None


class CredentialStore(Protocol):
    """The per-host variation point. Satisfied structurally — no registration, no base class.

    Implementations are thin: read rows, return views; read one secret, return it. All
    precedence lives in `resolve.py` so both planes cannot disagree about it.
    """

    def connections(self, project_ref, integration: str) -> list[ConnectionView]:
        """Every identity this project may act as for `integration`, most-preferred first.

        The ORDER IS THE STORE'S to define and must be stable — the resolver takes the first
        own connection when the project has several, so an unstable order is a credential
        that changes between requests. Empty list when the project has none; never an
        exception, because "no GitHub connection" is an ordinary answer.
        """
        ...

    def secret(self, view: ConnectionView, kind: str) -> str | None:
        """The secret for that identity, or None when this store has no source for `kind`.

        None is an ABSENT CAPABILITY, never a stub that raises: the cloud store holds no
        Claude subscription token at all (it lives in the desktop OS keychain), and asking
        it for one must be a refusal the caller can handle, not a crash.
        """
        ...
