"""Crop bytes: the caps, the magic-byte sniff, and the digest rule.

TREAT THE BYTES AS HOSTILE. This is an image from a customer's page, encoded by a browser
we do not control, uploaded by a content script that shares a DOM with the customer's own
JavaScript, and it is served back on OUR origin and named in a GitHub PR body. Every check
here exists because the declared metadata is a claim, not a fact:

  * `Content-Type` is a claim. A PNG (or an HTML document) announced as `image/webp` is
    refused by SNIFFING the leading bytes — the same reasoning `api_attachments.py` applies
    when it serves only a frozen set of types inline and never the uploader's word for it.
  * the byte count in the packet's AssetRef is a claim. The cap is enforced on what
    actually arrived.
  * `sha256` is a claim AND is frequently absent: `crypto.subtle` exists only in a secure
    context and the extension injects on `http://` too, so an insecure page sends the
    literal `unavailable:no-subtle-crypto` rather than faking a digest. That sentinel means
    NOT PROVIDED — it is not a mismatch, and treating it as one would make every plain-http
    dev server undeliverable. A value that IS 64 hex characters is checked and must match.

This module is pure: bytes and dicts in, verdicts out, no ORM and no request. That is what
lets every branch be tested without a database.
"""

import hashlib
import logging
import re

logger = logging.getLogger('varic.devtools')

# Per asset. The client caps the longest edge at 1600px and encodes WebP q0.8, which is
# 40–300KB typical and about 1.5 MiB for a pathological full-width photographic crop — so
# 2 MiB clears real traffic with headroom and still refuses anything that is not a crop.
# It must ALSO stay under Django's DATA_UPLOAD_MAX_MEMORY_SIZE (4 MiB, config/settings.py):
# `request.body` raises RequestDataTooBig above that, which is a 500 unless caught, so the
# contract cap is deliberately the smaller of the two and the caller catches the other.
MAX_ASSET_BYTES = 2 * 1024 * 1024
# Per build, across every asset. One build is one page's marks; 24 crops at the typical
# size is ~7 MiB and this ceiling is what stops a loop uploading 2 MiB at a time forever.
MAX_BUILD_ASSET_BYTES = 16 * 1024 * 1024
# Per build. A build covers at most MAX_ROUTES pages and a designer does not leave 24
# distinct CROPPED marks across them — only region and draw take a picture; the cap is a
# spend ceiling, not a product limit.
MAX_ASSETS_PER_BUILD = 24

# The sentinel an insecure page sends in place of a digest. Must equal `NO_DIGEST` in
# apps/extension/src/capture/cropAsset.ts.
NO_DIGEST = 'unavailable:no-subtle-crypto'

_HEX64 = re.compile(r'^[0-9a-f]{64}$')

# Magic bytes -> canonical media type. Raster only, and SVG is deliberately absent for the
# same reason api_attachments.py excludes it: an SVG is a script container, and this route's
# read half serves bytes back on the app's own origin.
_PNG = b'\x89PNG\r\n\x1a\n'
_JPEG = b'\xff\xd8\xff'
_RIFF = b'RIFF'
_WEBP = b'WEBP'

ACCEPTED_TYPES = ('image/webp', 'image/png', 'image/jpeg')


class AssetError(Exception):
    """A rejection with a sentence a designer can act on. The caller turns it into a 400."""


def sniff(data: bytes) -> str | None:
    """The REAL media type of `data`, or None when it is not an image we accept.

    Returns the canonical type; the caller stores THAT and never the declared one.
    """
    if data.startswith(_PNG):
        return 'image/png'
    if data.startswith(_JPEG):
        return 'image/jpeg'
    # RIFF....WEBP — the four length bytes at offset 4 are skipped, so a truncated header
    # (fewer than 12 bytes) falls through to None rather than IndexError-ing.
    if len(data) >= 12 and data[:4] == _RIFF and data[8:12] == _WEBP:
        return 'image/webp'
    return None


def declared_ref(packet: dict, asset_id: str) -> dict | None:
    """The AssetRef the packet already declared for `asset_id`, or None.

    The upload carries BYTES ONLY. Everything else — role, dimensions, digest — is read
    from the packet the client already submitted, because a second copy of the metadata on
    the upload request is a second thing to disagree with the record. It also means an
    upload for an id nobody declared has nowhere to land, which is what stops this endpoint
    from being anonymous storage keyed on a build id.
    """
    for ref in (packet or {}).get('assets') or []:
        if isinstance(ref, dict) and str(ref.get('asset_id') or '') == asset_id:
            return ref
    return None


def check_bytes(data: bytes, ref: dict) -> str:
    """Cap + sniff + digest. Returns the SNIFFED media type, or raises AssetError."""
    if not data:
        raise AssetError('The upload had no bytes.')
    if len(data) > MAX_ASSET_BYTES:
        raise AssetError(
            f'This image is {len(data)} bytes; the cap is {MAX_ASSET_BYTES} per image. '
            'Crop a smaller region, or take the mark without a screenshot.'
        )
    actual = sniff(data)
    if actual is None:
        raise AssetError(
            'These bytes are not a PNG, JPEG or WebP image. The upload is refused on what '
            'the bytes ARE, not on what the request said they were.'
        )
    declared = str((ref or {}).get('media_type') or '')
    if declared and declared != actual:
        raise AssetError(
            f'The packet declared {declared} but these bytes are {actual}. '
            'Refusing rather than storing an image under the wrong type.'
        )
    verify_digest(data, str((ref or {}).get('sha256') or ''))
    return actual


def verify_digest(data: bytes, declared: str) -> bool:
    """True when a real digest was supplied AND matched; False when none was supplied.

    Raises AssetError only on a genuine MISMATCH. The three cases are distinct on purpose:
    absent (a `http://` page), unverifiable-by-shape (anything that is not 64 hex), and
    wrong. Only the last is an attack shape; the first is a Tuesday.
    """
    if not _HEX64.match(declared or ''):
        return False
    if hashlib.sha256(data).hexdigest() != declared:
        raise AssetError(
            'The uploaded bytes do not match the sha256 the packet declared for this '
            'image. Nothing was stored.'
        )
    return True


# ── the UNCLAIMED window ──────────────────────────────────────────────────────
# Upload no longer happens inside a build, so the per-BUILD ceilings above can no longer be
# the only wall: they are checked at ingest, which is AFTER the bytes are on disk. What
# stands between an authenticated token and unbounded storage is this — a ceiling on assets
# a user holds that no packet has claimed yet.
#
# Deliberately generous against MAX_ASSETS_PER_BUILD (24): a designer may mark up several
# pages before pressing Build once, and refusing a crop mid-session is a far worse failure
# than holding a few megabytes for an hour. The sweeper, not this cap, is what reclaims
# space; this only bounds the blast radius of a client in a loop.
MAX_UNCLAIMED_ASSETS = 120
MAX_UNCLAIMED_BYTES = 96 * 1024 * 1024
# How long an unreferenced asset lives before the sweeper takes it. Long enough that a
# designer can crop, get distracted, and still press Build on the same session; short enough
# that a closed tab does not leave bytes on disk indefinitely. Orphans are NEW — under the
# old shape an asset could not exist without a build — and this is their whole lifecycle.
UNCLAIMED_TTL_HOURS = 24


def check_unclaimed_room(unclaimed_count: int, unclaimed_bytes: int, incoming: int) -> None:
    """The per-USER ceiling on assets no packet has claimed yet. Same contract as
    `check_room`: counts as they are BEFORE this upload, and a sentence a designer can act
    on rather than a bare 400."""
    if unclaimed_count >= MAX_UNCLAIMED_ASSETS:
        raise AssetError(
            f'You have {unclaimed_count} images waiting on a build; the cap is '
            f'{MAX_UNCLAIMED_ASSETS}. Press Build to use them, or wait for them to expire.'
        )
    if unclaimed_bytes + incoming > MAX_UNCLAIMED_BYTES:
        raise AssetError(
            f'Your images waiting on a build would total {unclaimed_bytes + incoming} '
            f'bytes; the cap is {MAX_UNCLAIMED_BYTES}.'
        )


def check_room(existing_count: int, existing_bytes: int, incoming: int) -> None:
    """The per-BUILD ceilings. Called with the counts as they are BEFORE this upload, and
    with a re-upload of an existing asset excluded by the caller — a retry must never be
    refused for spend it already accounted for."""
    if existing_count >= MAX_ASSETS_PER_BUILD:
        raise AssetError(
            f'This build already has {existing_count} images; the cap is '
            f'{MAX_ASSETS_PER_BUILD} per build.'
        )
    if existing_bytes + incoming > MAX_BUILD_ASSET_BYTES:
        raise AssetError(
            f"This build's images would total {existing_bytes + incoming} bytes; the cap "
            f'is {MAX_BUILD_ASSET_BYTES} per build.'
        )


def claim_for_build(build, packet: dict, user) -> tuple[int, list[str]]:
    """Bind every asset this packet NAMES to the build that names it.

    The names came from `create_extension_asset`, so a name that resolves is proof the
    pixels are already on disk — this is the moment an asset stops being unclaimed and
    starts belonging to a build (and, through it, a project). It is also what re-arms the
    `post_delete` lifecycle: an asset dies with its build exactly as before.

    SCOPED TO THE UPLOADER, and unclaimed. Either half missing would let a packet adopt
    bytes it does not own: another tenant's asset, or one already spoken for by an earlier
    build. Returns `(claimed, missing)` — `missing` is every declared name that resolved to
    nothing, which the caller surfaces as a warning rather than a refusal. A build whose
    picture did not arrive is still a build worth running; it just runs text-only, and the
    per-mark description says so rather than pretending an image is there.
    """
    from ..models import ExtensionAsset

    declared = [
        str((ref or {}).get('asset_id') or '')
        for ref in (packet.get('assets') or [])
        if isinstance(ref, dict)
    ]
    declared = [name for name in declared if name]
    if not declared:
        return 0, []
    claimed = ExtensionAsset.objects.filter(
        asset_id__in=declared, owner=user, build__isnull=True
    ).update(build=build, project=build.project)
    found = set(
        ExtensionAsset.objects.filter(asset_id__in=declared, build=build).values_list(
            'asset_id', flat=True
        )
    )
    return claimed, [name for name in declared if name not in found]


# The largest crop sent on to an agent.
MAX_SHOT_BYTES = 2 * 1024 * 1024


def mark_assets(build) -> list:
    """`(mark key, asset_id)` for every delivered, sendable crop of the build's ACTIVE marks,
    in mark order, each asset listed once under the first mark that names it. A packet that
    defeats the parser answers an empty list."""
    from resolver_core import parse_packet
    from resolver_core.packet import declared_shot_ids

    from .ingest import entry_ref

    try:
        packet = parse_packet(build.packet)
        active = {id(e) for e in packet.active_entries()}
        rows = {a.asset_id: a for a in build.assets.all()}
        out, seen = [], set()
        for i, entry in enumerate(packet.entries):
            if id(entry) not in active:
                continue
            key = entry_ref(entry.entry_id, i)
            for asset_id in declared_shot_ids(entry, packet.entry_targets(entry)):
                row = rows.get(asset_id)
                if row is None or asset_id in seen or row.size > MAX_SHOT_BYTES:
                    continue
                seen.add(asset_id)
                out.append((key, asset_id))
        return out
    except Exception:
        logger.exception('build %s: mark-asset listing failed — answering none', build.build_id)
        return []
