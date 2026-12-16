"""Which connections a step may ASK — the policy both planes share (OWNED_MCP_CLIENT §D5).

A source is a connection that carries an ADDRESS, or one whose server Varic RUNS itself
(`hosted_id`: MongoDB, `integrations.hosted`) — `is_source` asks both. The Slack workspace
varic posts to and the GitHub account it opens pull requests with are connections for a
different job; they are in neither list. Every source is either offered, or named with the
reason it was not: turned off in Integrations, a recorded state outside `USABLE`, a
transport the client cannot speak, or a header the wire cannot carry. A source dropped
without a reason is the failure `not_reached[]` exists to prevent. Two connections with
one name are told apart by `#<id>` on the second, so the report never says `logs` twice.

THE HEADER MAP IS FORWARDED WHOLE (R329). The connector before this took one Bearer token
and nothing else, so a row with an `X-Api-Key`, or Sentry's `Authorization: Sentry-Bearer
<token>`, was refused as "cloud-unusable". The owned client sends whatever the row stored,
verbatim; nothing here judges a scheme. A row someone SIGNED IN to (`public_config.auth ==
'oauth'`, MCP authorization) is the second mode: its stored access token becomes one
`Authorization: Bearer` header, so the client still sees a header map and nothing else. The
token is fresh by the time it gets here — the host renews it first and marks a row it could
not reach for renewal `RENEW_FAILED`, and one whose signer left the workspace `CONNECTOR_LEFT`
(never renewed), each named here in the same list as every other skip.

Rows cross this boundary as PLAIN DICTS — never a Django model, never a sqlite3.Row:
`{'id', 'name', 'integration', 'public_config', 'enabled', 'secret_config'}`. Each host
adapts its store to that shape and gets the same answer.
"""

import json
import re

from . import urlguard
from .provenance import AUTH, OAUTH, PRESET
from .state import EXPIRED, USABLE, row_state

_CONTROL = re.compile(r'[\x00-\x1f\x7f]')

#: Transports the owned client can DIAL at an address a row stored. A row's own `stdio` (or a
#: `command`) is refused: a row field never becomes a command. The one thing Varic runs is a
#: server it hosts itself (`hosted_id`, `integrations.hosted`), whose command comes from its
#: provider file, never from the row.
DIALABLE = ('http', 'sse')
HOSTED = 'hosted'
NO_CONNECTION_STRING = 'no connection string is stored — add it again in Integrations'

#: The node config key naming WHICH of the project's sources a step may ask — a JSON
#: array of connection ids, written by the picker on the node. Absent means every
#: source, which is what every seeded step ships with; `[]` means none. Read once,
#: here, for both planes.
SOURCES_SELECTED = 'sources_selected'

#: A TRANSIENT row key, never stored: the host tried to renew this row's sign-in and could not
#: reach the server. Set by the host's refresh pass; read only here.
RENEW_FAILED = 'renew_failed'

#: A TRANSIENT row key, never stored: the person who signed in is no longer a member, so the
#: host skipped the grant (no renewal either). Set by the host's refresh pass; read only here.
CONNECTOR_LEFT = 'connector_left'


def selected_ids(config):
    """The ids a node restricted itself to, as a set of strings — or `None` for ALL.

    Absent, `None`, `''` and anything unparseable read as ALL, the way `caps()` treats a
    garbled cap: a typo in a config blob must not fail a run. A list, or a JSON string
    of one, reads as the set of `str(x)` for integers and integral floats (`7.0`) and
    `str(x).strip()` for string items — blanks, bools, non-integral floats (`7.5` names
    no connection anyone ticked) and the NaN/Infinity `json.loads` lets through are all
    dropped, the way the picker drops them. An empty list is `set()` — the node literally
    says "only these: none"."""
    raw = (config or {}).get(SOURCES_SELECTED)
    if isinstance(raw, str):
        if not raw.strip():
            return None
        try:
            raw = json.loads(raw)
        except ValueError:
            return None
    if not isinstance(raw, list):
        return None
    ids = set()
    for item in raw:
        if isinstance(item, bool):
            continue
        if isinstance(item, int):
            ids.add(str(item))
        elif isinstance(item, float):
            if item.is_integer():  # False for NaN and ±Infinity too
                ids.add(str(int(item)))
        elif isinstance(item, str) and item.strip():
            ids.add(item.strip())
    return ids


def _id_order(rid):
    # `isdecimal`, not `isdigit`: '²'.isdigit() is True and int('²') raises.
    return (0, int(rid), '') if rid.isdecimal() else (1, 0, rid)


def stored_headers(secret_config):
    """The header map a by-address row stored, DOUBLE-DECODED.

    The secret blob is decrypted JSON, and the form stores the header map as a JSON STRING
    inside it (`install.ts`: `secrets: {headers: JSON.stringify(parsed)}`). One decode
    returns a string, which iterates as characters — which looks like a header map with no
    `Authorization` in it rather than an error. Verified against a row the running app
    wrote.
    """
    raw = (secret_config or {}).get('headers')
    if isinstance(raw, dict):
        return raw  # already a map: tolerated, because a future writer may not re-encode
    try:
        got = json.loads(raw or '{}')
    except (TypeError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _headers(secret_config):
    """`(headers, problem)` — the map, or the one sentence naming why it cannot be sent.

    A CR/LF INSIDE a value makes httpx refuse the request, which the run would then
    report as "connection closed": a server blamed for a form field. SURROUNDING
    whitespace is stripped first, not refused: a paste with a trailing newline dialled
    under the retired connector (PR-5, 2026-09-12; its `bearer_token` stripped it), and a row that worked yesterday
    must not become a `not_reached` line over a character nobody can see."""
    items = {}
    for k, v in stored_headers(secret_config).items():
        key, value = str(k).strip(), str(v).strip()
        if not key:
            continue
        if _CONTROL.search(key) or _CONTROL.search(value):
            return {}, f'header {key} contains a control character'
        items[key] = value
    return items, ''


def _connected_by(cfg):
    signed = cfg.get(OAUTH)
    return str((signed if isinstance(signed, dict) else {}).get('connected_by_name') or '').strip()


def _signed_in(row, name):
    """`(headers, problem)` for a signed-in row: the stored access token as the one header."""
    if row.get(CONNECTOR_LEFT):
        who = _connected_by(row.get('public_config') or {}) or 'the person who connected it'
        return {}, f'{who} is no longer on this project — reconnect it in Integrations'
    if row.get(RENEW_FAILED):
        return {}, f'couldn’t reach {name} to renew the sign-in'
    tokens = (row.get('secret_config') or {}).get(OAUTH)
    token = str((tokens if isinstance(tokens, dict) else {}).get('access_token') or '')
    if not token.strip():
        return {}, 'nobody has signed in — connect it in Integrations'
    if _CONTROL.search(token):
        return {}, 'the stored sign-in contains a control character'
    return {'Authorization': f'Bearer {token.strip()}'}, ''


def _display_names(rows):
    """Each source-shaped row's name, the second and later of a repeated name suffixed
    with `#<id>` so the run's report can tell two connections called `logs` apart."""
    seen, names = {}, []
    for row in rows:
        name = row.get('name') or ''
        seen[name] = seen.get(name, 0) + 1
        names.append(name if seen[name] == 1 else f'{name}#{row.get("id")}')
    return names


def address(row) -> str:
    """The row's ADDRESS; `''` for none. One of the two things that make a connection a
    source — a reader asking "is this a source" asks `is_source`, which reads both."""
    return str((row.get('public_config') or {}).get('url') or '').strip()


def hosted_id(row) -> str:
    """The id of the server Varic RUNS for this row ('' for none): `public_config.hosted`, when
    the row's integration is that same id (`integration='mongodb'`, never `'database'`)."""
    hosted = str((row.get('public_config') or {}).get('hosted') or '').strip()
    return hosted if hosted and hosted == row.get('integration') else ''


def is_source(row) -> bool:
    """THE predicate a reader asks "is this a source": an address, or a server Varic hosts."""
    return bool(address(row) or hosted_id(row))


def addressed_ids(rows, selected):
    """`selected` narrowed to the ids of rows that carry an ADDRESS — `None` stays `None`.

    For a caller whose selection spans MORE than sources. Chat's picker lists the project's
    databases beside them, and `resolve_sources` reports every selected id it finds no
    address for as "not a connection of this project" — true of a node's stale tick, false
    of a database the person ticked a second ago. Such a caller narrows first and checks
    foreign ids at its own door.
    """
    if selected is None:
        return None
    have = {str(r.get('id')) for r in rows if is_source(r)}
    return {s for s in selected if s in have}


def guard(sources, *, private_ok):
    """`(sources, not_reached)`: dialled from a server that is not the user's own machine, a
    source at an internal or plain-http address is refused, and the rest carry `pin`, the
    address judged, so a later DNS answer cannot move the dial."""
    kept, refused = [], []
    for source in sources:
        if source['transport'] == HOSTED:
            # No address to judge here: its relay judges every host the child reaches, at spawn.
            kept.append({**source, 'private_ok': private_ok})
            continue
        why, addresses = urlguard.judge(source['url'], private_ok=private_ok)
        if why:
            refused.append({'name': source['name'], 'reason': why})
        else:
            kept.append({**source, 'pin': urlguard.pin_for(source['url'], addresses)})
    return kept, refused


def resolve_sources(rows, execution_mode, selected=None):
    """`(sources, not_reached)` for a project's connection rows.

      - `sources`     — `[{'id', 'name', 'transport', 'url', 'auth'}]`, ready to dial, with
                        `auth = {'mode': 'headers', 'headers': {…the whole map…}}`.
      - `not_reached` — `[{'name', 'reason'}]`, one per source-shaped row that was skipped.
      - `selected`    — `selected_ids(config)`: `None` offers every row (today's answer,
                        byte for byte); a set restricts the step to those ids.

    Nothing is dialled here. Reachability is the runtime's fact, learned by dialling, and
    it joins this list afterwards.

    A DESELECTED ROW IS SILENT — in neither list. `with_facts` clamps the confidence on any
    non-empty `not_reached`, and `brief()` tells the model to write "not checked" for
    everything in it (llm_core/sources/facts.py:70-78, :102-116); a human's deliberate
    choice on the node is not a gap in the evidence, so it must not land there — and a
    deselected row that is also turned off is not reported either. A SELECTED id that
    matches no row IS a gap: that connection really could not be asked (R330), so it is
    named as not a connection of this project — true alike for a row deleted in
    Integrations, an id that never carried an address, and a definition copied from
    another project, whose ids match nothing here; the run says so instead of running
    silently source-less.
    """
    sources, not_reached = [], []
    rows = [r for r in rows if is_source(r)]
    # Names are deduped over EVERY url-bearing row, before the selection applies, so the
    # `#<id>` suffix a twin carries does not move when its namesake is deselected.
    matched = set()
    for row, name in zip(rows, _display_names(rows), strict=True):
        if selected is not None:
            if str(row.get('id')) not in selected:
                continue
            matched.add(str(row.get('id')))
        cfg = row.get('public_config') or {}
        url = address(row)
        if not row.get('enabled', True):
            not_reached.append({'name': name, 'reason': 'turned off in Integrations'})
            continue
        # `row_state`, not a hand-rolled check: it is the exact predicate the Integrations
        # row shows, so a source this refuses is one the reader can see refused there.
        state = row_state(cfg, row.get('integration') or '', execution_mode)
        signed_in = cfg.get(AUTH) == 'oauth'
        if signed_in and state == EXPIRED:
            who = _connected_by(cfg)
            whose = f'{who}’s' if who else 'the'
            reason = f'{whose} sign-in expired — reconnect it in Integrations'
            not_reached.append({'name': name, 'reason': reason, 'id': str(row.get('id'))})
            continue
        if state not in USABLE:
            not_reached.append({'name': name, 'reason': f'connection is {state}'})
            continue
        if hosted := hosted_id(row):
            secret = str((row.get('secret_config') or {}).get('connection_string') or '').strip()
            if not secret:
                not_reached.append({'name': name, 'reason': NO_CONNECTION_STRING})
                continue
            sources.append(
                {
                    'id': str(row.get('id')),
                    'name': name,
                    'transport': HOSTED,
                    'hosted': hosted,
                    'integration': hosted,
                    'read_only': cfg.get('read_only') is not False,
                    'connection_string': secret,
                }
            )
            continue
        transport = str(cfg.get('transport') or '').strip().lower() or 'http'
        if transport not in DIALABLE:
            not_reached.append(
                {'name': name, 'reason': f'{transport} is not a transport this client speaks'}
            )
            continue
        if signed_in:
            headers, problem = _signed_in(row, name)
        else:
            headers, problem = _headers(row.get('secret_config'))
        if problem:
            # A sign-in row's reason names the row, so the run can link straight to it.
            gap = {'name': name, 'reason': problem}
            not_reached.append({**gap, 'id': str(row.get('id'))} if signed_in else gap)
            continue
        source = {
            'id': str(row.get('id')),
            'name': name,
            'transport': transport,
            'url': url,
            'auth': {'mode': 'oauth' if signed_in else 'headers', 'headers': headers},
        }
        # The preset a row was saved from rides along only when there is one, so the runtime
        # can add that preset's `guide` to the server's line (`llm_core.sources.source_line`).
        preset = cfg.get(PRESET)
        if isinstance(preset, str) and preset:
            source['preset'] = preset
        sources.append(source)
    for rid in sorted((selected or set()) - matched, key=_id_order):
        not_reached.append({'name': f'source #{rid}', 'reason': 'not a connection of this project'})
    return sources, not_reached
