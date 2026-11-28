"""Which of a connected server's models may run (D2, Ashwani 2026-10-18).

A connection keeps one Test server summary PER MODEL (`checks.models[model id]`). Only a
model whose last test was Ready (or Ready with warnings) is selectable — in the chat picker,
agents and workflow steps alike — and every surface that would run another one refuses it
by name. A test adds or replaces that model's entry; the others stay while the address and
key are the ones they were tested against.

NO RECORD MEANS NOTHING IS TESTED (E1, Ashwani 2026-10-18: "there is no user using this
product"): a connection with no `checks` record has every model untested, and none runs
until it passes.

Pure: dicts in, answers out. The stored blob is the host's (`ProjectCredential.endpoint`);
the host hands it over.
"""

from .. import urlguard

V = 2
SELECTABLE = ('ready', 'ready_with_warnings')

UNTESTED = (
    "{model} hasn't passed Test server on this project's server yet. Test it in Settings → AI → "
    'My model, then pick it again.'
)
#: The picker's capability for a listed model that may not be picked yet.
CAPABILITY = 'untested'


def tested(stored):
    """`{model: summary}` from a stored connection; `{}` when it has no record."""
    record = (stored or {}).get('checks') if isinstance(stored, dict) else None
    models = record.get('models') if isinstance(record, dict) else None
    # An entry under no model (a run that never named one) is nobody's result: never read.
    return {k: v for k, v in models.items() if str(k).strip()} if isinstance(models, dict) else {}


def _clean(name):
    """The model's own id: trimmed, without the `endpoint/` namespace a picker row carries."""
    name = str(name or '').strip()
    return name[len('endpoint/') :] if name.startswith('endpoint/') else name


def selectable(stored, name):
    return (tested(stored).get(_clean(name)) or {}).get('verdict') in SELECTABLE


def blocked(stored, names):
    """The listed names that may not be picked yet, in order."""
    return [n for n in names or () if not selectable(stored, n)]


def refusal(stored, name):
    """The sentence a turn or step on `name` is refused with, or ''."""
    return '' if selectable(stored, name) else UNTESTED.format(model=_clean(name))


def _same(stored, base_url, token):
    return (
        isinstance(stored, dict)
        and urlguard.same_server(stored.get('base_url'), base_url)
        and str(stored.get('auth_token') or '').strip() == str(token or '').strip()
    )


def merged(stored, base_url, token, model, summary):
    """The `checks` record after `summary` (one model's) is added. Other models' entries are
    kept only when the address and key are the ones they were tested against."""
    models = dict(tested(stored)) if _same(stored, base_url, token) else {}
    if str(model or '').strip():  # a result for no model is stored for none
        models[model] = summary
    return {'v': V, 'models': models}


def _models(stored) -> dict:
    """What a test found per model (`compat.models`): {model: facts dict}."""
    compat = (stored or {}).get('compat') if isinstance(stored, dict) else None
    models = compat.get('models') if isinstance(compat, dict) else None
    return (
        {m: f for m, f in models.items() if isinstance(f, dict)} if isinstance(models, dict) else {}
    )


def thinking(stored):
    """The models a test saw think before answering (`compat.models[m].thinks`)."""
    return [m for m, facts in _models(stored).items() if facts.get('thinks')]


def windows(stored):
    """Each model's context window a test measured (`compat.models[m].window`)."""
    return {
        m: facts['window']
        for m, facts in _models(stored).items()
        if isinstance(facts.get('window'), int) and facts['window'] > 0
    }


def merged_compat(stored, base_url, token, found):
    """The `compat` record after a test found `found`: the ONE rule both writers (the save and a
    check run on the saved connection) use. What was just found wins, per model; what other
    models measured is kept only while the address and key are the ones they were measured on."""
    kept = dict(stored.get('compat') or {}) if _same(stored, base_url, token) else {}
    found = dict(found or {})
    models = {**(kept.get('models') or {}), **(found.get('models') or {})}
    return {**kept, **found, **({'models': models} if models else {})}
