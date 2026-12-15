"""Your server: the wire shapes for a model server the user runs.

Mirrors `orchestrator/web_schemas_settings.py` field for field, INCLUDING the name `token`
rather than `auth_token` — the SPA is compiled once for both planes, so a field spelled two
ways is a pane that works on one backend and silently sends nothing on the other.
"""

from ninja import Schema


class EndpointTestIn(Schema):
    # A CANDIDATE connection: what the user has typed so far, nothing stored yet. The token is
    # optional because a server started without one is a supported configuration — the server's
    # own 401 is what says a key is needed, not a client-side required-field.
    base_url: str = ''
    token: str = ''
    # THE FALLBACK FOR DISCOVERY, not a setting. `GET /v1/models` is what spares everyone
    # typing a model id, and a vendor Anthropic-compatible endpoint has no such route — it
    # serves `/v1/messages` and nothing else. So this is read only where the server produced
    # no list of its own, and the server's own answer always wins where there is one.
    model: str = ''


class EndpointWriteIn(Schema):
    # The same fields as the candidate above, and that is deliberate rather than lazy: the
    # save adopts a Test server run on exactly these, so a client that skipped Test cannot
    # store an address the guard refuses or a server nobody could reach.
    base_url: str = ''
    token: str = ''
    # THE FALLBACK FOR DISCOVERY, not a setting. `GET /v1/models` is what spares everyone
    # typing a model id, and a vendor Anthropic-compatible endpoint has no such route — it
    # serves `/v1/messages` and nothing else. So this is read only where the server produced
    # no list of its own, and the server's own answer always wins where there is one.
    model: str = ''
    # The finished Test server run this save stands on. Optional: a save with none adopts
    # the newest matching run of this person's by fingerprint, and refuses (409) without one.
    check_run_id: str = ''


class EndpointStatusOut(Schema):
    # The listing's fingerprint (`team_pass.fingerprint`): the team pass carries the same one,
    # so the desktop tells whether its pass still matches the server by one comparison.
    listing: str = ''
    # WHAT A READ MAY SAY ABOUT A SERVER CONNECTION. `CredentialStatusOut`'s discipline, one
    # credential over: presence, never the secret — and here not the full address either,
    # because a pasted `https://user:tok@box` puts a secret inside the non-secret half.
    connected: bool = False
    # scheme://host[:port] — the userinfo and the path are dropped on the way out.
    host: str = ''
    # Discovered at validation time, in the order the server listed them. Model IDS ONLY: this
    # list is the whole reason nobody has to type one.
    models: list[str] = []
    # Which of the ids above the server said can only EMBED — bare ids, the same spelling as
    # `models`, a subset of it. A second list rather than a shape change, so an older reader of
    # `models` is untouched; empty means the server classified nothing, which is every model
    # selectable and never a guess. Answered here because a caller cannot re-derive it: the
    # capability routes are on the user's own box and R351 forbids a re-probe on read.
    embedding_models: list[str] = []
    # Whether that server can run a TOOLED turn — 'tools' / 'no-tools' / 'unknown'. A
    # property of the server, not of a model: a box can serve this whole wire and still hand
    # a tool call back as ordinary text, and a step that offered tools then reports success
    # having read nothing. Empty and 'unknown' are the same answer — nobody could ask — and
    # only 'no-tools' is ever acted on, so a connection stored before this existed is
    # untouched.
    tool_support: str = ''
    # THE COMPATIBILITY RECORD, keyed by model: `{measured_at, models: {id: {tools, window,
    # window_source, accepts, needs, needs_tokens, verdict}}}`. Served so the pane can show
    # what the connect measured; a model absent from it is unknown, and unknown says nothing.
    compat: dict = {}
    # Whether a key is stored, never which. A server with no key is the keyless case, not an
    # error, so this is genuinely independent of `connected`.
    token_set: bool = False
    # The summary of the Test server run the connection was saved on — statuses only
    # (`credentials_core.checks.summary`). Empty for a connection saved before checks existed.
    checks: dict = {}


class EndpointChecksIn(EndpointTestIn):
    # Test the connection this project already saved (its address and key, never sent back
    # to the browser) on the model named here. The result is added to that connection's
    # per-model summary when the run ends (D2).
    stored: bool = False


class EndpointChecksStartOut(Schema):
    run_id: str


class EndpointCheckRunOut(Schema):
    # A page of a Test server run (`devtools.endpoint_checks.view`): the rows that arrived
    # after the reader's cursor, and — once it has ended — the roll-up. Rows carry redacted
    # evidence and are served only to the person who started the run.
    run_id: str
    state: str
    seq: int = 0
    tested_model: str = ''
    requested_model: str = ''
    rows: list[dict] = []
    error: str = ''
    verdict: str = ''
    blocking: list[str] = []
    unfinished: list[str] = []
    unconfirmed: list[str] = []
    warnings: list[dict] = []
    models: list[str] = []
    embedding_models: list[str] = []
    needs_model: bool = False
    requests: int = 0
    min_window: int = 0
    wire: str = ''
    # Seconds a run has sat queued with nothing picking it up; 0 once it runs.
    queued_s: int = 0
    # What the run is waiting on ("Your server is loading the model…"), '' when nothing.
    note: str = ''
    # The server accepted a plain-http address to an allowed private host (R797 item 5).
    http_note: str = ''
