"""Tool names on the wire: `<server>__<tool>`, the same on every vendor (D6).

Google matches a tool result to its call by NAME and mints `name::N` ids, so two servers
that each expose `search` would collide without a prefix. The prefix is the connection's
own name sanitised, so the run's report names the thing the customer named. Both halves
are capped so the whole name fits every vendor's 64-character limit, and a catalog tool
can never be shadowed: `read_file` is not a valid namespaced name.
"""

SERVER_LIMIT = 24
TOOL_LIMIT = 38
NAME_LIMIT = 64
SEP = '__'


def wire_name(name, limit=SERVER_LIMIT):
    """A name as a wire identifier: ASCII alphanumerics, `-` and `_`, capped, never empty,
    never digit-led.

    ASCII on purpose — `str.isalnum()` says yes to `é` and `日`, and the vendors' name
    grammars do not; one such character 400s the WHOLE tools list. Gemini also requires
    a letter or underscore first, so a digit-led name is prefixed."""
    safe = ''.join(
        c if ((c.isascii() and c.isalnum()) or c in '-_') else '-' for c in (name or '').strip()
    )
    safe = safe.strip('-')
    if safe[:1].isdigit():
        safe = '_' + safe
    safe = safe[:limit].rstrip('-')
    return safe or 'source'


def namespaced(server, tool):
    return f'{wire_name(server, SERVER_LIMIT)}{SEP}{wire_name(tool, TOOL_LIMIT)}'


def dedupe(names):
    """The same names, with `-2`, `-3`… appended to repeats, in order, still under the cap."""
    out, seen = [], {}
    for name in names:
        n = seen.get(name, 0) + 1
        seen[name] = n
        if n == 1:
            out.append(name)
            continue
        suffix = f'-{n}'
        out.append(name[: NAME_LIMIT - len(suffix)] + suffix)
    return out
