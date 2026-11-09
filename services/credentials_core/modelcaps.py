"""Which of a server's models can hold a CONVERSATION — asked of the server, never guessed.

`GET /v1/models` answers what a box serves and nothing about what each model IS. Some of
what comes back are EMBEDDING models: they turn text into vectors for search, they carry no
chat template and no instruction tuning, and asking one a question returns an error or
noise. An LM Studio install may hold exactly one model and have it be an embedding model, so the
picker there offered one row and that row failed.

NO NAME MATCHING. "embed" in an id is a coincidence, not a fact — `text-embedding-3-large`
and `embedgemma` happen to say it, a fine-tune called `qwen-embodied` says it and chats
fine, and a locally renamed `mymodel:latest` says nothing at all. The servers in this family
publish the real answer next door to the OpenAI-compatible list:

    Ollama     POST /api/show  {"model": id}  -> {"capabilities": ["embedding"]}
                                                 {"capabilities": ["completion", ...]}
    LM Studio  GET  /api/v0/models            -> {"data": [{"id": ..., "type": "embeddings"}]}

Verified against a live Ollama on 2026-09-14. LM Studio's native route was read from its
REST documentation and NOT exercised here — there is no LM Studio reachable from this tree.

UNKNOWN IS NOT NO, and that is the whole discipline of this module — `refuse_sdk`'s rule in
`llm_core/providers/base.py` applied to a different question. This returns the ids a server
POSITIVELY classified as embedders; a server that answers neither route, answers a shape
nobody recognises, or runs out of the budget below produces `()`. An empty answer therefore
means "nothing said no", every caller reads a missing id as selectable, and a box we cannot
interrogate keeps every model it had. Guessing in the confident direction would hide a
working model behind a sentence its owner cannot argue with.

A SECOND ASYMMETRY: a model Ollama reports as BOTH `embedding` and `completion` is
selectable. The claim being made is "this one cannot chat", and a server that says it can
chat has refuted it.

BOUNDED, because Ollama answers per model and a human is waiting behind the Test button. One
call to LM Studio's listing settles a whole box; Ollama costs one request per model, so the
pass carries a wall-clock budget and stops asking when it is spent — the models it never got
to stay unknown, which is the selectable answer. The first server that does not answer a
route ends that route's attempt after ONE request, not after N.

Its own module rather than more of `validate.py` (~400 lines, ceiling 500), at the seam
`urlguard.py` was split on: this is a follow-up conversation with a server that has already
been reached and judged, and nothing it learns can reach `Verdict.error`.

IT BORROWS `serverprobe`'s CLOCK rather than starting one. The deadline arrives as an
argument because the budget that matters is the WHOLE connect conversation's: a pass that
began its own 8 seconds after the discovery call had already spent 20 would hold a request
thread for the sum of two budgets nobody added up. Same reason its requests go through
`bounded` — one byte cap and one set of timeouts for every call this package makes to a
server it does not run.
"""

import time

from . import bounded, urlguard

#: LM Studio's native listing — one request that types every model it holds.
_LMSTUDIO_PATH = '/api/v0/models'
#: Ollama's per-model detail. POST, and the body names the model.
_OLLAMA_SHOW = '/api/show'

#: Ollama's capability vocabulary, the two entries that decide this question.
_EMBEDDING = 'embedding'
_COMPLETION = 'completion'

#: LM Studio's `type` for a model that only embeds. Both spellings accepted — the
#: documented value is the plural, and a single-character difference is not worth a
#: mis-classification if a build ever ships the other.
_LMSTUDIO_EMBEDDING_TYPES = ('embeddings', 'embedding')

#: This pass's OWN ceiling, applied on top of whatever the caller has left. The connection
#: is already proven by the time it runs, so this is the optional half of the answer and
#: must never be the reason a Test button feels broken.
BUDGET_S = 8


def embedding_models(base_url, headers, ids, until):
    """The subset of `ids` this server SAID it embeds with, in the order it listed them.

    `headers` are the probe's own — the same key, sent to the same box — so a server that
    guards its whole surface answers these routes too. `until` is the whole conversation's
    deadline; this pass takes the EARLIER of that and its own ceiling, so it can shorten the
    caller's budget and never extend it.
    """
    served = [i for i in ids if i]
    if not served:
        return ()
    deadline = min(until, bounded.deadline(BUDGET_S))
    found = _lmstudio_types(base_url, headers, served, deadline)
    if found is None:
        found = _ollama_capabilities(base_url, headers, served, deadline)
    return tuple(i for i in served if i in (found or ()))


def _lmstudio_types(base_url, headers, served, deadline):
    """LM Studio's typed listing as a set of embedder ids, or None when that was not it.

    A body whose rows carry no `type` at all is NOT an answer — it is some other server that
    happens to serve this path — so it returns None and lets the Ollama route try, rather
    than reporting an empty set that would end the pass claiming nothing embeds.
    """
    if deadline - time.monotonic() <= 0:
        return None
    try:
        status, body = bounded.get(urlguard.probe_url(base_url, _LMSTUDIO_PATH), headers, deadline)
    except Exception:
        return None
    if status != 200:
        return None
    rows = _rows(body)
    if rows is None:
        return None
    typed = [r for r in rows if isinstance(r.get('type'), str)]
    if not typed:
        return None
    return {
        r['id']
        for r in typed
        if isinstance(r.get('id'), str) and r['type'].lower() in _LMSTUDIO_EMBEDDING_TYPES
    }


def _ollama_capabilities(base_url, headers, served, deadline):
    """Ollama's per-model capabilities as a set of embedder ids, or None when nothing answered.

    STOPS AT THE FIRST NON-ANSWER. A server that does not speak this route refuses the first
    model, and asking it about the other forty would spend the budget proving the same thing
    forty more times. Models never reached stay unknown, which is selectable.
    """
    url = urlguard.probe_url(base_url, _OLLAMA_SHOW)
    found = set()
    answered = False
    for model in served:
        if deadline - time.monotonic() <= 0:
            break
        try:
            status, body = bounded.post(url, headers, {'model': model}, deadline)
        except Exception:
            break
        if status != 200:
            break
        caps = _capabilities(body)
        if caps is None:
            break
        answered = True
        # BOTH means it chats. The claim is "this cannot hold a conversation", and a server
        # listing `completion` beside `embedding` has already denied it.
        if _EMBEDDING in caps and _COMPLETION not in caps:
            found.add(model)
    return found if answered else None


def _rows(body):
    """The dict entries of a `{"data": [...]}` body, or None when the body is not one.

    Every entry is checked rather than trusted, for `_model_ids`' reason one file over: this
    body is written by whatever the user pointed at.
    """
    parsed = bounded.loads(body)
    data = parsed.get('data') if isinstance(parsed, dict) else None
    if not isinstance(data, list):
        return None
    return [r for r in data if isinstance(r, dict)]


def _capabilities(body):
    """The `capabilities` strings of an `/api/show` body, or None when it has none.

    None is "this server did not answer the question", and it is what stops the loop. An
    empty list would be a server that answered and named nothing, which this route does not
    do — but it would still be an answer, and reading it as one is the honest shape.
    """
    parsed = bounded.loads(body)
    caps = parsed.get('capabilities') if isinstance(parsed, dict) else None
    if not isinstance(caps, list):
        return None
    return [c for c in caps if isinstance(c, str)]
