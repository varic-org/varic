"""The owner-facing codebase-rulebook view-model and mutation schemas.

Re-exported from devtools.schemas.
"""

from ninja import Schema


class RulebookOut(Schema):
    system_md: str = ''
    user_md: str = ''
    export_cache: str = ''
    export_hash: str = ''
    scan_state: str = (
        'none'  # none | pending | scanning | ready | failed — UI disables rescan while in flight
    )
    # The sentence the UI renders VERBATIM beside the state. It is the only reason line there
    # is, so every state sends one — an empty string next to a spinner is the wedge again.
    scan_status: str = ''
    # SERVER-computed: pending, and nothing is alive to claim it. The browser cannot date the
    # queue. Absent ⇒ False ⇒ the rescan button stays disabled, which is the safe side.
    pending_stale: bool = False
    # The column is nullable; this is not. The UI renders a red banner from a non-empty value
    # and a fallback sentence from an empty one, so a null would banner nothing in red.
    scan_error: str = ''


class RulebookUserPatch(Schema):
    user_md: str
