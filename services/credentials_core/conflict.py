"""Resolving a conflict: which two rows it is between, and what the survivor keeps.

`provenance.py` writes the conflict record (`conflict` / `conflict_winner_id` /
`was_effective`) and `preference_key` reads it. This is the third side: what happens when the
user finally answers R293's question. It is pure dict work over `public_config`, so it lives
here rather than twice — a Django `Connection` and a sqlite row disagree about everything
except this field, and the one thing a mirror of this logic would get wrong is the same on
both planes.

THE SHARP EDGE, and the reason `survivor_public_config` takes the loser at all:
`was_effective` — R293's *"the record of what was effective before the change survives on the
connection"* — is written on the LOSING row, because that is the row adoption created and the
row whose existence has to be explained. Deleting the loser is therefore the exact moment
"which key was billing last week?" stops being answerable, unless it is carried across first.
A resolution that only cleared the conflict flags would look completely correct and lose it.
"""

from .provenance import CONFLICT, CONFLICT_WINNER_ID, WAS_EFFECTIVE


def conflict_pair(public_configs, conn_id):
    """The two row ids the conflict involving `conn_id` is between, or None.

    `public_configs` is `{row_id: public_config}` for ONE project+integration — the caller's
    tenant scope, so nothing here can reach across one. Either row addresses the conflict:
    the marked row carries the record, and the winner it names does not carry anything at
    all, so a surface that has only the winner's id in hand still resolves.
    """
    marked = _marked(public_configs, conn_id)
    if marked is None:
        return None
    winner = (public_configs[marked] or {}).get(CONFLICT_WINNER_ID)
    if winner not in public_configs:
        # The recorded winner is gone (deleted on another screen). There is no conflict left
        # to resolve and nothing to choose between; the caller reports not-found rather than
        # inventing a second party.
        return None
    return marked, winner


def _marked(public_configs, conn_id):
    if conn_id not in public_configs:
        return None
    if (public_configs[conn_id] or {}).get(CONFLICT):
        return conn_id
    for row_id, config in public_configs.items():
        if (config or {}).get(CONFLICT) and (config or {}).get(CONFLICT_WINNER_ID) == conn_id:
            return row_id
    return None


def survivor_public_config(survivor, loser):
    """The survivor's `public_config` once the user has chosen it.

    Carries `was_effective` over from the row about to be deleted and clears the conflict
    record. Never overwrites a `was_effective` the survivor already has: exactly one of the
    two rows carries one (adoption writes it on the row it created), so a value on the
    survivor is the record and a value on the loser is the record — they are never both, and
    preferring the survivor's own is what keeps that true if they ever are.
    """
    out = dict(survivor or {})
    was = (loser or {}).get(WAS_EFFECTIVE)
    if was is not None and WAS_EFFECTIVE not in out:
        out[WAS_EFFECTIVE] = was
    out.pop(CONFLICT, None)
    out.pop(CONFLICT_WINNER_ID, None)
    return out
