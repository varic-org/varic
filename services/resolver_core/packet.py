"""The evidence packet -> dataclasses, defensively. Never raises on payload content.

TWO capture-mode vocabularies exist in the tree right now and both must parse:
`apps/extension/src/types/packet.ts` emits `element|measurement|region|drawing|
devtools_capture`, while `services/backend/devtools/extension/ingest.py:KNOWN_MODES`
recognises `pick|measure|region|draw|devtools_diff`. That drift is real and worth fixing at
the source, but the resolver is downstream of a client it does not control, so it accepts
both and canonicalises. A mode it has never met becomes `UNKNOWN` with the original string
kept on `raw_mode` — carried, not interpreted, and never a crash.
"""

from dataclasses import dataclass, field

from .packet_target import as_dict, as_list, as_str, parse_target, str_map

ELEMENT = 'element'
MEASUREMENT = 'measurement'
REGION = 'region'
DRAWING = 'drawing'
DEVTOOLS = 'devtools_capture'
UNKNOWN_MODE = 'unknown'

MODE_ALIASES = {
    'element': ELEMENT,
    'pick': ELEMENT,
    'measurement': MEASUREMENT,
    'measure': MEASUREMENT,
    'region': REGION,
    'drawing': DRAWING,
    'draw': DRAWING,
    'devtools_capture': DEVTOOLS,
    'devtools_diff': DEVTOOLS,
}

# `intent.kind` values that mean free ink rather than a resolved element. Plan OQ-1 puts
# these in evidence class C whatever else the packet carries.
INK_KINDS = frozenset({'ink', 'arrow', 'free_marquee', 'region', 'scribble'})

# `intent.image.delivery` when the crop was captured but its bytes were never uploaded.
# Must equal `ImageDelivery` in apps/extension/src/capture/bitmapSource.ts.
PENDING_UPLOAD = 'pending_upload'


@dataclass
class Entry:
    entry_id: str = ''
    mode: str = UNKNOWN_MODE
    raw_mode: str = ''
    note: str = ''
    supersedes: str = ''
    target_ids: list = field(default_factory=list)
    intent: dict = field(default_factory=dict)
    created_at: str = ''
    #: WHERE THIS MARK WAS MADE, when the client said. A build covers one origin but may
    #: cover several pages of it — a designer marks up /pricing, walks to /demo and marks
    #: again, and both go in one build. The envelope's `page` describes where the session
    #: BEGAN, so it cannot answer this for the second page and must not be asked to.
    page: dict = field(default_factory=dict)
    raw: dict = field(default_factory=dict)

    @property
    def intent_kind(self) -> str:
        return as_str(self.intent.get('kind'))

    @property
    def is_ink(self) -> bool:
        """Region/draw ink — geometry the designer drew, not an element they picked."""
        return self.mode in (REGION, DRAWING) or self.intent_kind in INK_KINDS

    @property
    def image(self) -> dict:
        """The screenshot evidence for this mark, ONLY if the pixels actually arrived.

        THREE facts, and they are separate on purpose (see `ImageDelivery` in
        apps/extension/src/capture/bitmapSource.ts): a key that is absent, a capture that
        FAILED (`available: false`), and a crop that was taken but never uploaded
        (`delivery: 'pending_upload'`). The bytes ride out of band — the packet cap is
        1 MiB — so a packet is routinely submitted BEFORE its crops are delivered, and an
        entry naming an asset id nobody uploaded looks identical to one whose pixels are
        sitting in storage unless something reads this field.

        A PENDING IMAGE IS AN ABSENT IMAGE. Nothing downstream may treat it as evidence,
        because there is no way to fetch it and no guarantee there ever will be — the
        upload can fail, the tab can close. Returning `{}` rather than the dict is what
        makes "check the delivery flag" impossible to forget at the call site.
        """
        raw = self.intent.get('image')
        if not isinstance(raw, dict) or raw.get('available') is not True:
            return {}
        if as_str(raw.get('delivery')) == PENDING_UPLOAD:
            return {}
        return raw

    @property
    def page_url(self) -> str:
        """The full URL of the page this mark was made on, or '' to fall back."""
        return as_str(self.page.get('url'))

    @property
    def page_path(self) -> str:
        """The ROUTE this mark was made on — the single fact that pins ONE instance of a
        shared component. Getting this wrong is not a cosmetic error: the resolver is told
        in as many words that the route is what separates the definition from the one usage
        the designer meant, so a mark labelled with the wrong page is a confidently wrong
        edit on a page nobody was looking at."""
        return as_str(self.page.get('path'))

    @property
    def page_title(self) -> str:
        return as_str(self.page.get('title'))

    @property
    def declared_image_id(self) -> str:
        """The asset id this mark names for its screenshot, WHATEVER the delivery says.

        Deliberately not gated on `delivery`, and `image` above deliberately is. They
        answer different questions and both are needed:

          * `image` — "may I treat the packet's own claim as evidence?" No, when the claim
            was made before the upload could have happened.
          * this — "which id would I ASK A STORE for?" That question has an answer even
            when the flag is stale, and the flag is ALWAYS stale for a delivered crop: the
            client flips `delivery` on its in-page copy after the PUT succeeds, and the
            packet was submitted minutes earlier and is never rewritten server-side.

        So a reader with a `seams.ShotStore` uses this and lets the store say no. A reader
        without one uses `image` and treats a pending crop as absent, exactly as before.
        """
        raw = self.intent.get('image')
        if not isinstance(raw, dict) or raw.get('available') is not True:
            return ''
        return as_str(raw.get('asset_id'))

    @property
    def image_pending(self) -> bool:
        """A crop WAS taken for this mark and has not arrived. Worth saying out loud to a
        reader — 'no screenshot' and 'a screenshot you cannot see' are different facts."""
        raw = self.intent.get('image')
        return isinstance(raw, dict) and as_str(raw.get('delivery')) == PENDING_UPLOAD


@dataclass
class Packet:
    packet_id: str = ''
    envelope_version: int = 0
    client: str = ''
    origin: str = ''
    branch: str = ''
    project_hint: int | None = None
    url: str = ''
    route: str = ''
    title: str = ''
    targets: dict = field(default_factory=dict)
    entries: list = field(default_factory=list)
    assets: list = field(default_factory=list)
    build_hints: list = field(default_factory=list)
    environment: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)
    raw: dict = field(default_factory=dict)

    def target(self, target_id: str) -> object | None:
        return self.targets.get(target_id)

    def entry_targets(self, entry: Entry) -> list:
        """Targets an entry names, skipping ids the packet never interned. A dangling id
        is a warning, not a failure — the entry may still be resolvable from its note."""
        out = []
        for tid in entry.target_ids:
            found = self.targets.get(tid)
            if found is not None:
                out.append(found)
        return out

    def active_entries(self) -> list:
        """Current STATE, not the log. Re-capture supersedes (plan §6.4).

        ENVELOPE 2 MAKES THIS THE IDENTITY on `entries`: the client parks replaced entries
        in the packet's own `superseded` array, so `entries` is already the live set. The
        set built below is not empty — a live entry still carries its `supersedes` ref — but
        nothing it names is present, so the filter removes nothing. That is the whole point of the split — seven
        readers had to remember this rule, and the ingest's docstring named the hazard: an
        end that missed it silently re-created the collapse. Now a reader that forgets is
        still correct.

        The filter STAYS because envelope-1 installs linger (unpacked zip, no auto-update)
        and send the inline shape, where it is still load-bearing."""
        superseded = {e.supersedes for e in self.entries if e.supersedes}
        return [e for e in self.entries if e.entry_id not in superseded]


def declared_shot_ids(entry, targets=()) -> list:
    """Every asset id this ONE mark declares a picture for, best first, no repeats.

    The mark's own crop leads: on a region or a draw it IS the mark, and on an element pick
    it is the framing shot. A target's `crop_asset_id` follows — those are per-element crops
    the client attached, useful and secondary.

    ORDER IS THE BUDGET. A caller caps how many pictures it will pay for, and the cap bites
    from the end, so this list must be sorted by how much the picture is worth rather than
    by where it happened to be found.
    """
    out: list = []
    first = entry.declared_image_id
    if first:
        out.append(first)
    for target in targets or ():
        asset_id = as_str(getattr(target, 'crop_asset_id', ''))
        if asset_id and asset_id not in out:
            out.append(asset_id)
    return out


def parse_entry(obj) -> Entry:
    raw = as_dict(obj)
    raw_mode = as_str(raw.get('mode'))
    return Entry(
        entry_id=as_str(raw.get('entry_id')),
        mode=MODE_ALIASES.get(raw_mode, UNKNOWN_MODE),
        raw_mode=raw_mode,
        note=as_str(raw.get('note')),
        supersedes=as_str(raw.get('supersedes')),
        target_ids=[as_str(t) for t in as_list(raw.get('targets')) if as_str(t)],
        intent=as_dict(raw.get('intent')),
        created_at=as_str(raw.get('created_at')),
        page=as_dict(raw.get('page')),
        raw=raw,
    )


def parse_packet(obj) -> Packet:
    """Anything -> Packet. A non-dict, a null, a list, a packet from a newer client: all
    produce a Packet with warnings, never an exception."""
    warnings: list = []
    if not isinstance(obj, dict):
        return Packet(warnings=[f'packet is {type(obj).__name__}, not an object'], raw={})

    site = as_dict(obj.get('site'))
    page = as_dict(obj.get('page'))
    schema = as_dict(obj.get('schema'))
    envelope = schema.get('envelope')
    if not isinstance(envelope, int) or isinstance(envelope, bool):
        warnings.append('schema.envelope missing or not an integer')
        envelope = 0

    targets = {}
    for tid, tobj in as_dict(obj.get('targets')).items():
        targets[str(tid)] = parse_target(str(tid), tobj)

    entries = []
    for eobj in as_list(obj.get('entries')):
        entry = parse_entry(eobj)
        if entry.mode == UNKNOWN_MODE:
            warnings.append(
                f'unrecognised capture mode {entry.raw_mode!r}; carried, not interpreted'
            )
        for tid in entry.target_ids:
            if tid not in targets:
                warnings.append(f'entry {entry.entry_id} references unknown target {tid}')
        entries.append(entry)

    hint = site.get('project_hint')
    route = as_str(page.get('path'))
    if not route:
        warnings.append('page.path absent; the route cannot pin an instance')

    return Packet(
        packet_id=as_str(obj.get('build_id')),
        envelope_version=envelope,
        client=as_str(schema.get('client')),
        origin=as_str(site.get('origin')),
        branch=as_str(site.get('branch')),
        project_hint=hint if isinstance(hint, int) and not isinstance(hint, bool) else None,
        url=as_str(page.get('url')),
        route=route,
        title=as_str(page.get('title')),
        targets=targets,
        entries=entries,
        assets=[as_dict(a) for a in as_list(obj.get('assets'))],
        build_hints=[as_dict(b) for b in as_list(obj.get('build_hints'))],
        environment=str_map(obj.get('environment')),
        warnings=warnings,
        raw=obj,
    )
