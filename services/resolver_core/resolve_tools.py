"""The agent's tools, and their dispatch. R4: verbs, not a handout.

`answer` and `refuse` are tools rather than a parsed final message on purpose — a model
that must call `answer(path, line, kind)` cannot end its turn with a paragraph that
sounds like an answer but names no file. `refuse` is a first-class outcome, not a failure
path: plan §8.2 says class C asks rather than guesses, and a resolver with no way to say
"I could not tell" will always say something.

`record_candidate` is what makes BACKTRACKING legible. The model may record several
locations, keep searching, and answer with an earlier one — and the rejected candidates
survive into the verdict, which is the difference between a log that can train a scorer
and a log that only ever shows the winner.
"""

from .packet_target import as_int, as_str
from .seams import ToolSpec
from .verdict import CALL_SITE, DEFINITION, UNKNOWN_KIND, Candidate, CodeLocation

TOOLS = (
    ToolSpec(
        'grep',
        'Regex-search the repo. args: pattern (required), glob (optional regex on the '
        'file path), limit (optional, default 40).',
        {'pattern': 'str', 'glob': 'str?', 'limit': 'int?'},
    ),
    ToolSpec(
        'read_file',
        'Read a line range of one file. args: path (required), start (optional, '
        '1-indexed), end (optional).',
        {'path': 'str', 'start': 'int?', 'end': 'int?'},
    ),
    ToolSpec(
        'list_dir',
        'List one directory. args: path (optional, repo root when omitted).',
        {'path': 'str?'},
    ),
    ToolSpec(
        'record_candidate',
        'Note a location you are considering, then keep looking. args: path, line, '
        'kind (definition|call_site), why.',
        {'path': 'str', 'line': 'int', 'kind': 'str', 'why': 'str'},
    ),
    ToolSpec(
        'answer',
        'Final answer. args: path, line, kind (definition|call_site — say which, and if '
        'you genuinely cannot tell say unknown), why, confidence (A|B|C — your own read; '
        'it can only LOWER the band, never raise it).',
        {'path': 'str', 'line': 'int', 'kind': 'str', 'why': 'str', 'confidence': 'str?'},
    ),
    ToolSpec(
        'refuse',
        'Say you could not identify the code with confidence. This is a correct outcome '
        'when the evidence is weak; a guess is not. args: reason.',
        {'reason': 'str'},
    ),
)

TOOL_NAMES = tuple(t.name for t in TOOLS)
TERMINAL = ('answer', 'refuse')


def _kind(value: str) -> str:
    value = (value or '').strip().lower().replace('-', '_').replace(' ', '_')
    if value in ('definition', 'def', 'component', 'declaration'):
        return DEFINITION
    if value in ('call_site', 'callsite', 'usage', 'instance', 'use'):
        return CALL_SITE
    return UNKNOWN_KIND


def _location(args: dict) -> CodeLocation:
    return CodeLocation(
        path=as_str(args.get('path')).lstrip('/'),
        line=as_int(args.get('line')),
        kind=_kind(as_str(args.get('kind'))),
        symbol=as_str(args.get('symbol')),
    )


def dispatch(call, repo, state) -> str:
    """Run one tool call against the repo. Returns the text fed back to the model.

    Never raises: a bad regex, a missing file, a path outside the checkout all come back as
    a message the model can act on. An exception here would end a run that still had a good
    answer two greps away."""
    args = call.args if isinstance(call.args, dict) else {}
    name = call.name
    try:
        if name == 'grep':
            pattern = as_str(args.get('pattern'))
            if not pattern:
                return 'ERROR: grep needs a pattern.'
            limit = as_int(args.get('limit'), 40) or 40
            glob = as_str(args.get('glob')) or None
            hits = repo.grep(pattern, glob=glob, limit=min(limit, 60))
            # WHAT THE SEARCH COULD NOT SEE, said out loud. `grep` skips any file over the
            # read cap, so "no matches" and "one match" were both reported as if the whole
            # repo had been searched — and an agent that believes a count is exact stops
            # looking. `evidence.classify` already refuses to grant exact-evidence bands over
            # an incomplete view; this is the same fact told to the MODEL, which is the other
            # thing reasoning about the number.
            #
            # A TRAILING NOTE, never a synthetic hit: anything shaped like a hit gets counted
            # by whatever measures `len(hits)`, which is precisely the miscount being fixed.
            skipped = []
            probe = getattr(repo, 'unreadable_files', None)
            if callable(probe):
                try:
                    skipped = probe(glob=glob) or []
                except Exception:  # noqa: BLE001 — a probe that fails is not a failed grep
                    skipped = []
            note = (
                ''
                if not skipped
                else f'\nNOTE: {len(skipped)} file(s) were not searched and may also match: '
                + ', '.join(str(s) for s in skipped[:5])
                + (' …' if len(skipped) > 5 else '')
            )
            if not hits:
                return f'no matches for {pattern!r}{note}'
            return '\n'.join(f'{h.path}:{h.line}: {h.text}' for h in hits) + note

        if name == 'read_file':
            path = as_str(args.get('path'))
            if not path:
                return 'ERROR: read_file needs a path.'
            body = repo.read_file(
                path,
                start=as_int(args.get('start'), 1) or 1,
                end=as_int(args.get('end')) or None,
            )
            return body or '(empty range)'

        if name == 'list_dir':
            return '\n'.join(repo.list_dir(as_str(args.get('path')))) or '(empty)'

        if name == 'record_candidate':
            location = _location(args)
            if not location.path:
                return 'ERROR: record_candidate needs a path.'
            state.candidates.append(
                Candidate(location=location, why=as_str(args.get('why')), step=state.step)
            )
            return f'noted candidate {location.path}:{location.line} ({location.kind})'

        if name == 'answer':
            location = _location(args)
            if not location.path:
                return 'ERROR: answer needs a path.'
            if not repo.exists(location.path):
                return (
                    f'ERROR: {location.path} does not exist in this checkout. '
                    'Search again, or refuse.'
                )
            state.answer = {
                'location': location,
                'why': as_str(args.get('why')),
                'confidence': as_str(args.get('confidence')),
            }
            return 'answer recorded'

        if name == 'refuse':
            state.refusal = as_str(args.get('reason')) or 'no reason given'
            return 'refusal recorded'

        return f'ERROR: no tool named {name!r}. Available: {", ".join(TOOL_NAMES)}'
    except FileNotFoundError as exc:
        return f'ERROR: not found: {exc}'
    except ValueError as exc:
        return f'ERROR: {exc}'
    except Exception as exc:  # a host RepoTools may raise anything
        return f'ERROR: {type(exc).__name__}: {exc}'
