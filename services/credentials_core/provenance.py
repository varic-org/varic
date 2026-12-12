"""What adoption records on a connection: the key names, and where a secret came from.

These are PERSISTED key names. They are written by one plane's backfill and read by the
other's resolver and, later, by a UI — so a second copy would be a mirror nobody checks,
which is exactly the thing `docs/ARCHITECTURE.md` §5 ranks below shared code. Four consumers
already (both adopters, both stores), which is past the rulebook's leaf threshold.

Nothing here knows a plane, a table or an ORM: these are strings and the rules for using
them. `public_config` is non-secret by definition on both planes, so nothing in this module
may ever name a secret.
"""

#: Set on a row a backfill created, naming the store the secret came OUT of. Provenance lives
#: here and NEVER in `name`: the name is what the user reads and edits forever, and "Imported"
#: stamped into it makes every migrated project look like an artifact permanently.
ADOPTED_FROM = 'adopted_from'
ADOPTED_ON = 'adopted_on'

#: Set on the LOSING row of a conflict (R293): both secrets survive, neither is merged, and
#: `conflict_winner_id` names the row that acts so the resolver keeps the promise instead of
#: keeping it by accident. `was_effective` records which source drove which surface BEFORE the
#: change, so "which key was billing last week?" stays answerable.
CONFLICT = 'conflict'
CONFLICT_WINNER_ID = 'conflict_winner_id'
WAS_EFFECTIVE = 'was_effective'

#: Validation state, carried WITH the secret. A gate that reads "is set" from one record and
#: "was validated" from another is the two-store defect wearing a different hat.
VALIDATED_AT = 'validated_at'
TOKEN_SCOPES = 'token_scopes'
VALIDATION_ERROR = 'validation_error'

#: The vendor said the GRANT IS GONE — not "this secret is wrong" but "whatever access you
#: had has ended". A separate key rather than a phrase inside `validation_error`, because the
#: two have DIFFERENT REMEDIES and a state is what a screen can offer a button for: a rejected
#: credential wants a different secret, an expired grant wants the same account signed in
#: again. Parsing the sentence to tell them apart would be the classifier living in the reader,
#: which is the defect `state.py` exists to delete.
GRANT_EXPIRED = 'grant_expired'

#: How a by-address MCP row authenticates: `'headers'` (a pasted header map, the default when
#: absent) or `'oauth'` (someone signed in, MCP authorization). Written by the sign-in callback,
#: never by the form, so a form save must not wipe it.
AUTH = 'auth'
#: Who signed in and against which server: `{issuer, resource, connected_by_id,
#: connected_by_name, connected_at, scope}`. The tokens themselves live in
#: `secret_config['oauth']` (`{access_token, refresh_token, expires_at, scope, client_id,
#: client_secret?}`), never here.
OAUTH = 'oauth'

#: Every key adoption may write. The gate is this set, not a list of fields to remember not to
#: copy — `repo` is the one that matters on cloud (`Project.github_repo` is the single source
#: of truth there), and a set catches the next one too.
PUBLIC_CONFIG_KEYS = frozenset(
    {
        ADOPTED_FROM,
        ADOPTED_ON,
        CONFLICT,
        CONFLICT_WINNER_ID,
        WAS_EFFECTIVE,
        VALIDATED_AT,
        TOKEN_SCOPES,
        VALIDATION_ERROR,
        GRANT_EXPIRED,
        AUTH,
        OAUTH,
    }
)

#: THE ADDRESS OF A SERVER SPOKEN TO BY ADDRESS. A second reserved set, and the split is
#: deliberate rather than tidy.
#:
#: `PUBLIC_CONFIG_KEYS` answers two different questions with one set: what an ADOPTION may
#: write, and what a row EDIT must not wipe. Those coincide for every key above — a
#: validation stamp is both written by adoption and preserved across an edit — and they come
#: apart here. An address must survive an edit (the PUT replaces `public_config` wholesale,
#: so a screen that reposts a row without it would erase where the server lives), but
#: adoption must NOT write one: adopting a secret out of another store says nothing about
#: which host it belongs to, and a key adoption may invent is a key adoption can get wrong.
#:
#: So this is not added to the set above, and the two sets are merged with DIFFERENT
#: PRECEDENCE — which is the whole design rather than a detail:
#:
#:   - a STAMP wins over what the form sent. The form never sends one, so anything arriving
#:     under those keys is a stale copy or a mistake.
#:   - an ADDRESS only FILLS IN. The form is exactly where a user changes it, so a stored
#:     address that won would make the field read-only — preservation turning into
#:     immutability, which is the failure the stamps' own test already warns about.
#:
#: Both planes' merge reads both sets: they must agree about where a server lives for the
#: same reason they must agree about whether its secret was checked.
TRANSPORT = 'transport'
URL = 'url'
#: The preset the address came from (`services/integrations/mcp/<id>.py`), written beside
#: `url` by Browse (R384) and read by the page for the row's mark and by Browse for
#: "Connected". Address-group state: a Replace on a by-address row posts no fields at all,
#: and without this a rename silently turned a Sentry row into a bordered "H".
PRESET = 'preset'
ADDRESS_KEYS = frozenset({TRANSPORT, URL, PRESET})

#: AN INTEGRATION'S OWN SETTINGS — the keys that are neither a stamp nor an address, but
#: without which the integration does not do what the user configured it to do. Kept with
#: ADDRESS precedence (a supplied value still wins; an OMITTED one is filled back in),
#: because the form is exactly where they are edited and a stored value that WON would make
#: the field read-only.
#:
#: IT EXISTS BECAUSE AN OMITTED KEY QUIETLY WIDENED AN AUTHZ CONTROL. The PUT replaces
#: `public_config` wholesale, `install.ts` drops blank fields before sending, and
#: `_approver_allowlist` reads an EMPTY approver list as "anyone in the channel may approve
#: a paid run" — so saving the Slack form with that box untouched turned a named-approver
#: list into no restriction at all, silently. `team_id` is the workspace binding the routing
#: itself is keyed on.
#:
#: PER INTEGRATION, and deliberately NOT one flat set: `approvers` means nothing to a GitHub
#: row, and a key reserved for everybody is a key nobody can reason about. Kept OUT of
#: `PUBLIC_CONFIG_KEYS` for the same reason `ADDRESS_KEYS` is — that set is the ADOPTION
#: write-allowlist, and a backfill has no business inventing an approver list.
#:
#: ONLY KEYS WITH A READER GO IN HERE. `team_name`, `bot_user_id` and `token_expires_at` are
#: written by the Slack OAuth callback and read by NOTHING in this repo — they are
#: diagnostics. Reserving them would protect values no behaviour depends on and make the
#: ones that matter harder to see.
INTEGRATION_KEYS = {
    #: read by `agentbuilder.tasks_slack._approver_allowlist`, `_resolve_slack_connection` and
    #: `devtools.slack_own_app.via` (a row Add to Slack made) respectively.
    'slack': frozenset({'approvers', 'team_id', 'installed_by', 'app_id'}),
}


def kept_keys(integration) -> frozenset:
    """The keys a row EDIT must fill back in when the form omits them: the address, plus
    whatever this integration's own settings are.

    One function rather than two lookups at each call site, because both planes' update
    paths merge the same group with the same precedence, and a plane that consulted one set
    and not the other is the drift the shared sets exist to delete.
    """
    return ADDRESS_KEYS | INTEGRATION_KEYS.get(integration, frozenset())


#: The values `adopted_from` takes — one per store a secret can be adopted OUT of. Cloud has
#: one; local has two, and they are different in kind: the machine store is a file the user
#: owns, the keychain is sealed and its bytes never enter a row at all.
FROM_PROJECT_CREDENTIAL = 'project_credential'
FROM_MACHINE_STORE = 'machine_store'
FROM_OS_KEYCHAIN = 'os_keychain'

#: `repo` is NOT in `PUBLIC_CONFIG_KEYS` on purpose. `Project.github_repo` is the single source
#: of truth on BOTH planes (the repo-ownership decision of 2026-09-07, R177 v2) — local gained
#: the field cloud always had — and `public_config['repo']` is a write-through DISPLAY MIRROR
#: ranked one rung below it. Keeping `repo` out of this set is what stops a mirror from being
#: promoted back into a second source of truth by an adoption that "helpfully" copies it.
#:
#: The two planes still WRITE it differently, and that is a surface difference rather than a
#: disagreement about ownership: cloud's adoption writes no repo key at all, while local's
#: stamps one alongside the record it fills, because the local canvas reads the row to warn
#: `That URL is for X — this project uses Y` and an adopted row with no repo makes that
#: warning silently stop working. Stated here because a reader who saw only one plane's
#: adoption would file the other as a bug.
REPO = 'repo'

#: The GitHub GRANT a row points at — the `connect_id` minted by `github/oauth/start/`, signed
#: into the OAuth state and stamped on the `GitHubAccount` by the callback.
#:
#: WRITTEN ON THE LOCAL PLANE ONLY, and its PRESENCE is what makes a row a POINTER: local
#: `connections.secret_config` is plaintext JSON on the user's disk (`db/schema.py`), so a
#: local Connect GitHub stores no token there at all — the bytes are sealed in the OS keychain
#: and arrive through the `VARIC_ORCH_GITHUB_TOKENS` spawn seam, exactly as the Claude
#: subscription's do. `credresolve._github_pat` reads this key to know which of the two kinds
#: of GitHub row it is looking at. Cloud needs no equivalent: it holds the grant itself and
#: matches a project's row to it by the secret, which a plaintext-free row cannot do.
#:
#: OUT of `PUBLIC_CONFIG_KEYS` for the same reason `REPO` is: an adoption that "helpfully"
#: copied it would hand one project's row the provenance of another project's grant.
GRANT_CONNECT_ID = 'connect_id'


def recorded_winner_ids(public_configs):
    """Every row id named as a conflict's winner by any row in this set."""
    return {(cfg or {}).get(CONFLICT_WINNER_ID) for cfg in public_configs} - {None}


def preference_key(row_id, public_config, winner_ids):
    """Sort key deciding WHICH of a project's connections acts. Shared, because a plane that
    ordered credentials differently would be a second precedence — the thing this package
    exists to delete.

    Two rungs, and creation order is the CALLER'S job: pass rows already in creation order and
    let `sorted`'s stability do the rest. Neither plane may use its own listing order here
    (cloud's `Connection.Meta.ordering` is `['integration', 'name']`, which makes preference
    ALPHABETICAL and a rename a silent credential change).

    1. **The recorded conflict winner.** Recording it is pointless if the resolver keeps the
       promise only by accident (R293 — the pre-existing connection wins).
    2. **A row the user made beats a row a backfill made.** "Oldest wins" is the right tiebreak
       between two rows that both predate us: age is evidence of what has been acting. It is
       the WRONG tiebreak between a migration artifact and a deliberate user act in the surface
       that is about to own credentials — there, intent beats age. R293 is unaffected: that is
       an adoption-time rule about two rows that already existed, and rung 1 still honours it.
    """
    return (row_id not in winner_ids, ADOPTED_FROM in (public_config or {}))


def acting_row_id(public_configs):
    """The id of the connection that ACTS, among one project+integration's rows.

    `public_configs` is `{row_id: public_config}` — the same shape `conflict_pair` takes, and
    the whole group, because which row acts is a property of the GROUP and not of any row.
    None for an empty group.

    IT EXISTS SO NOBODY REIMPLEMENTS `preference_key`. The wire row could not say which
    credential acts, so the surface that has to NAME the acting credential re-derived the
    order — in TypeScript, from the same three rules, independently. That is a second
    precedence in a second language, which is the exact defect this package was created to
    delete, and the Python side has already paid for one ordering bug (`Connection.Meta.
    ordering` is alphabetical, so a rename silently changed which token acted) that a copy is
    free to re-derive on its own schedule.

    Row ids ARE creation order on both planes — a Postgres `pk` and a sqlite `rowid` are both
    monotonic — so this sorts by id itself rather than making every caller remember to. That
    is the one thing `preference_key` deliberately leaves to its caller, because a STORE may
    have its own order; a plain id-keyed table does not.

    ENABLED ROWS ONLY — the caller filters, and both planes' serializers do. A turned-off
    connection is not a candidate to act (`resolve` drops it before every rung), so including
    one here would name it as the acting credential on a screen that has just greyed it out.
    The filter is the caller's because this function is handed `{row_id: public_config}` and
    `enabled` is a COLUMN, not a `public_config` key — which is the whole of D2.

    ROWS ONLY, AND THAT IS A LIMIT WORTH STATING RATHER THAN HIDING. The legacy identity and
    the shared varic-bot have no row, so they cannot appear here — but `resolve` ranks them
    alongside the rows, and a project whose `review_identity` is `bot` spends the bot's token
    while a row here still answers True. The field means "the row that acts AMONG ROWS", which
    is the question a surface listing rows can actually act on; "which identity acted" is
    `Resolved.source_label`, and a surface that must say THAT reads the resolver, not this.
    """
    if not public_configs:
        return None
    winners = recorded_winner_ids(public_configs.values())
    # `min` returns the FIRST minimum, so iterating in id order makes the tiebreak
    # oldest-first — the same stability `sorted` gives the two stores.
    return min(
        sorted(public_configs), key=lambda rid: preference_key(rid, public_configs[rid], winners)
    )
