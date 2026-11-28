"""The picker rows for a server the USER runs — the one part of the catalog that is
per-project and therefore cannot live in the generated catalog.

WHY HERE RATHER THAN BESIDE EITHER PLANE. Both planes owe a user the same list, and the
list is pure: two collections of names in, catalog-shaped rows out. It lived in
`orchestrator/harness_endpoint.py` while only the desktop could ask, and a cloud project
that connected a server got a picker with none of its models in it. Copying eighty lines
into `devtools/` would have made the two answers drift the way every hand-mirrored roster
in this repo eventually has; `docs/ARCHITECTURE.md` §5 ranks shared code above a mirror
test for exactly that reason, so the body moved and both planes call it.

It belongs in `llm_core/catalog/` because it reads nothing but `model_catalog_gen` and
holds no host: `test_llm_core_purity` is the standing proof of that, and the same
structural-read-as-an-ARGUMENT shape `providers/target.py` uses is what makes it true —
the host object stays with the host, and only the names cross.
"""

from . import model_catalog_gen as _catalog

#: The catalog capability string for a model that turns text into vectors and cannot hold a
#: conversation. Spelled the way the server spelled it (Ollama's own `capabilities` entry),
#: so nobody has to map a vocabulary on the way through.
EMBEDDING = 'embedding'
#: The picker's spelling of the one wire capability the registry declares for a user's
#: server that the composer paints a control for. Read through `_wire_capabilities` so
#: this file and `providers/registry.py` cannot disagree.
IMAGES = 'images'
#: A listed model that has not passed Test server on this connection yet (D2): the picker
#: shows it, disabled, with "test this model first". The host names them; a connection with
#: no test record names every model (E1).
UNTESTED = 'untested'
#: A model Test server saw think before it answered: an agent may set its thinking level.
THINKS = 'thinks'


def _wire_capabilities():
    from ..providers import registry  # lazy: a listing must not drag the vendor modules in

    return registry.REGISTRY[_catalog.ENDPOINT_PROVIDER].capabilities


def rows_from(
    model_ids, embedding_ids=(), untested_ids=(), source='', thinking_ids=(), windows=None
) -> list:
    """One picker row per model a project's own server said it serves.

    THE OVERLAY LIVES AT THE API LAYER AND NOWHERE LOWER. `model_catalog_gen.py` is
    generated, is byte-identical across four trees, and `--check` compares them — so it
    cannot hold a row whose existence depends on which project is being asked about. Here
    the project's own names ARE the input, and every caller APPENDS rather than edits: the
    checked-in catalog is untouched and a project with no connection gets exactly the list
    it got before this existed.

    EVERY FIELD THAT IS UNKNOWN IS EMPTY, and empty is a claim, not a gap:
      * `capabilities` — we have not asked the box whether it does images or tools, and
        the picker paints affordances off this list. Declaring nothing we have not wired
        is the rule a RuntimeProfile broke once by advertising tool-restriction it did
        not implement, leaving a read-only stage quietly holding write.

        THE ONE EXCEPTION IS `embedding`, and it is the same rule rather than a hole in
        it: the connect probe DID ask (`credentials_core.modelcaps`), and this is the
        server's own answer repeated. Only a model the server positively classified is
        named — a box that answers no capability route annotates nothing, and the picker
        reads a model it cannot name as selectable. The FACT travels; the SENTENCE the
        user reads is the picker's, the way every other blocked-row reason already is.
      * `images` IS the second exception, for the opposite reason: the registry declares
        the wire carries image blocks (`providers/registry.py`, `endpoint`), and local chat
        forwards them. Leaving it off read as "cannot" on screen — someone running llava
        was told their model can't read images (D13). Whether a given model LOOKS at an
        image is the model's business; refusing on an answer we do not have is an
        accusation, not a fact. The flag is read from the registry, never restated here.
      * `reasoning_levels` — [] is exactly what makes the picker draw NO thinking row
        (FB-19: the control exists only where a flag can deliver it). There is no
        per-call effort knob on this wire.
      * `context_window` — the window Test server measured (`windows`), else 0: the meta
        line prints nothing rather than a guessed number.
      * `tier` '' — tiers are a spend ladder across a vendor's own lineup; one box
        serving two unrelated open models has no cheap/mid/best to rank.

    The id is `endpoint/<model>` — the namespace `dialect_for`/`provider_for` reserve —
    so a row is routable by shape alone even on a surface that never saw this list.

    TWO COLLECTIONS, NOT A PROJECT, and that is what makes it plane-agnostic: the local
    store spells them `endpoint_models` / `endpoint_embedding_models` on the project row,
    the cloud spells them `models` / `embedding_models` inside one encrypted blob, and
    neither spelling is this module's business. Each host reads its own shape and hands
    over names. `embedding_ids` DEFAULTS TO EMPTY for the same reason the callers' own
    `getattr` defaults do — an absent annotation is a store written before the connect
    probe classified anything, which reads as "the server said nothing", i.e. every model
    it holds stays selectable. Positive evidence only.
    """
    embedders = {str(n).strip() for n in (embedding_ids or []) if str(n).strip()}
    untested = {str(n).strip() for n in (untested_ids or []) if str(n).strip()}
    thinkers = {str(n).strip() for n in (thinking_ids or []) if str(n).strip()}
    wire = [IMAGES] if IMAGES in _wire_capabilities() else []

    def capabilities(name):
        if name in embedders:
            return [EMBEDDING]
        if name in untested:
            return [UNTESTED]
        return [*wire, THINKS] if name in thinkers else wire

    return [
        {
            'id': f'{_catalog.ENDPOINT_PREFIX}{name}',
            'name': str(name),
            'provider': _catalog.ENDPOINT_PROVIDER,
            'runtime': _catalog.ENDPOINT_PROVIDER,
            'capabilities': capabilities(str(name).strip()),
            'reasoning_levels': [],
            'context_window': (windows or {}).get(str(name).strip()) or 0,
            'default_reasoning_level': '',
            'aliases': [],
            'tier': '',
            # Whose server serves it ('team': the team's, through Varic; '' this one's own).
            'source': source,
        }
        for name in (model_ids or [])
        if str(name).strip()
    ]
