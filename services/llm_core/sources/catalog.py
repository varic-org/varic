"""THREE meta-tools instead of every server's tools — the surface chat offers on every
dialect (GENERAL_CHAT_SPLIT_PLAN §2 "Any model", D-M2/D-M4/D-M5).

The real servers a project connects are 114 tools (Better Stack), 45 (GitHub), 33
(Honeycomb). Their JSON Schema is ~23k tokens in EVERY request: it drowns a small
open-weight model and costs a large one for nothing, on every turn, whether or not a
source is needed. So chat is offered `sources()`, `source_tools(source)` and
`source_call(source, tool, args)` — ~300 tokens idle, full detail fetched only for the one
server the question actually needs. The three are IDENTICAL on the Claude SDK path, the
owned vendor loop and the stdio proxy, because "it should run on any model, even open
weight" is the requirement, not a preference.

`source_tools` is a CATALOG LINE, not a schema dump: name, the tool's own one-line
description, and the REQUIRED arguments with their types. A model that wants the rest
learns it from the call's own error, which costs one round instead of 23k tokens a turn.

Grouping is by MEMBERSHIP — every spec carries its `source` — never by splitting a wire
name (`runtime.py`'s docstring forbids that, and a deduped `search-2` is why).

A workflow step is offered its servers whole and never sees this file.
"""

from .names import SEP, wire_name

NAMES = ('sources', 'source_tools', 'source_call')

_SOURCES = (
    'List the live data sources this project is connected to — name and one line each. '
    'Call this FIRST when a question needs data that is not in the code.'
)
_SOURCE_TOOLS = (
    'List what ONE source can do: one line per tool with its required arguments. Call '
    'this after `sources`, for the one source you need, before `source_call`.'
)
_SOURCE_CALL = (
    'Run one tool of one source and return its answer. `source` and `tool` are names '
    'from `source_tools`; `args` is an object of that tool arguments.'
)


def offers_catalog(runtime):
    """True when THIS runtime gets the three meta-tools instead of one proxy per source tool.

    READ-ONLY CHAT gets the catalog (this file's docstring says why). A WORKFLOW STEP keeps
    its per-tool proxies unchanged — it says so by being built `read_only=False`, which is
    `SourcesRuntime`'s own default and every workflow's build. The default is therefore
    FALSE: anything that does not SAY it is a read-only chat turn keeps today's proxies.

    That direction is load-bearing, and both halves are explicit. `Composite` carries a
    `sources` ATTRIBUTE (the runtime it wraps), so a truthiness test on the name alone reads
    as "can list its servers" for an object that cannot be called at all — hence `callable`.

    It lives HERE, beside the surface it selects, because three mounting sites ask it now:
    the Claude in-process server (`toolset`), and the stdio proxy the two CLI runners mount.
    """
    return getattr(runtime, 'read_only', False) is True and callable(
        getattr(runtime, 'sources', None)
    )


def catalog_tools(runtime):  # noqa: ARG001 — the surface is fixed; the runtime is the data
    """The three specs, in call order, in the package's own spec shape."""
    return [
        {'name': 'sources', 'description': _SOURCES, 'input_schema': _schema({})},
        {
            'name': 'source_tools',
            'description': _SOURCE_TOOLS,
            'input_schema': _schema(
                {'source': {'type': 'string', 'description': 'a name from `sources`'}},
                required=['source'],
            ),
        },
        {
            'name': 'source_call',
            'description': _SOURCE_CALL,
            'input_schema': _schema(
                {
                    'source': {'type': 'string', 'description': 'a name from `sources`'},
                    'tool': {'type': 'string', 'description': 'a name from `source_tools`'},
                    'args': {'type': 'object', 'description': "that tool's arguments"},
                },
                required=['source', 'tool', 'args'],
            ),
        },
    ]


def run(runtime, name, args):
    """`(text, is_error)` for one catalog call. NEVER RAISES: a broken source is an
    answer the model can read, not a crashed turn."""
    args = args if isinstance(args, dict) else {}
    try:
        if name == 'sources':
            return _sources(runtime)
        if name == 'source_tools':
            return _source_tools(runtime, str(args.get('source') or ''))
        if name == 'source_call':
            return _source_call(
                runtime,
                str(args.get('source') or ''),
                str(args.get('tool') or ''),
                args.get('args'),
            )
        return f'{name} is not a tool this turn has. These are: {", ".join(NAMES)}.', True
    except Exception as exc:  # noqa: BLE001 — the model reads the failure, the turn lives
        return f'{name} could not be answered: {type(exc).__name__}: {str(exc)[:120]}', True


def _sources(runtime):
    rows = runtime.sources()
    if not rows:
        return 'No sources are connected to this project.', False
    head = (
        f'{_count(len(rows), "source")} connected. Use source_tools(source) to see what one can do:'
    )
    return '\n'.join([head, *(f'{r["name"]} — {r["description"]}' for r in rows)]), False


def _source_tools(runtime, source):
    known = _known(runtime)
    if source not in known:
        return _unknown_source(source, known), True
    specs = _offered(runtime).get(source, [])
    if not specs:
        return f'{source} offers this turn no tools.', False
    head = f'{_count(len(specs), "tool")}. Run one with source_call(source, tool, args):'
    return '\n'.join([head, *(_line(spec) for spec in specs)]), False


def _source_call(runtime, source, tool, args):
    known = _known(runtime)
    if source not in known:
        return _unknown_source(source, known), True
    offered = {bare(spec): spec['name'] for spec in _offered(runtime).get(source, [])}
    wire = offered.get(tool) or (tool if tool in offered.values() else '')
    if not wire:
        return not_a_tool(tool, source, offered), True
    return runtime.call(wire, args if isinstance(args, dict) else {})


# ── rendering ────────────────────────────────────────────────────────────────


def _count(n, noun):
    return f'{n} {noun}' if n == 1 else f'{n} {noun}s'


def _schema(properties, required=None):
    out = {'type': 'object', 'properties': properties}
    if required:
        out['required'] = required
    return out


def _known(runtime):
    return [row['name'] for row in runtime.sources()]


def _offered(runtime):
    """`{source: [spec]}` by MEMBERSHIP — what this turn may actually call, so a tool the
    read-only runtime withheld is absent here too."""
    out = {}
    for spec in runtime.tools():
        out.setdefault(spec['source'], []).append(spec)
    return out


def bare(spec):
    """A tool's own name: its wire name minus the prefix its OWN source contributed."""
    prefix = wire_name(spec['source']) + SEP
    name = spec['name']
    return name[len(prefix) :] if name.startswith(prefix) else name


def _line(spec):
    """One tool, one line: `name(arg: type, …) — what it does`. Deliberately not the
    schema — six properties with descriptions is 500 characters, and 114 of those is the
    cost this whole file exists to avoid."""
    schema = spec.get('input_schema') or {}
    properties = schema.get('properties') or {}
    required = schema.get('required') or []
    args = ', '.join(f'{a}: {(properties.get(a) or {}).get("type") or "any"}' for a in required)
    description = next(
        (ln.strip() for ln in (spec.get('description') or '').splitlines() if ln.strip()), ''
    )
    mark = spec.get('mark')
    return (
        f'{bare(spec)}({args})'
        + (f' — {description}' if description else '')
        + (f' — {mark}' if mark else '')
    )


def not_a_tool(tool, source, have):
    """What a call to a tool `source` does not offer reads; `have` its tools' names."""
    return f'{tool} is not a tool of {source}. Its tools are: {", ".join(have) or "none"}.'


def _unknown_source(source, known):
    have = ', '.join(known) or 'none'
    named = source or '(no source named)'
    return f'{named} is not a source this project is connected to. These are: {have}.'
