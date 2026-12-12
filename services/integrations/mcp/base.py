"""What one MCP preset states — every field is UI copy or a wire fact, none of it runs."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Preset:
    id: str  # 'sentry' — the value the card and its search key carry
    name: str  # 'Sentry' — what the UI shows
    blurb: str  # one sentence under the name
    url: str  # the server's address, as the connection will store it
    address_help: str  # how the address may be narrowed (an org, a project) — shown under the field
    token_label: str  # the secret field's label
    token_header: str  # the header the token travels in
    token_prefix: str  # what precedes the token in that header, trailing space included
    token_help: str  # where to mint the token and what it must be allowed to do
    search: str  # lowercase words Browse's search matches
    #: How a person may connect it: 'oauth' (sign in on the vendor's own page, MCP
    #: authorization) and/or 'token' (paste one). The first is what the screen offers first.
    auth_modes: tuple = ('token',)
