"""Checks that hand the model Varic's real chat tools: one call, the right call, a result
used, an error recovered from, several calls in one turn."""

import re

from .. import serverprobe
from .catalog import check
from .result import FAILED, PASSED, RECOMMENDED, REQUIRED, Result, tally

CALL_PROMPT = 'Read the file README.md.'
PROSE_CALL = 'The model wrote the call as text instead of making one.'
NO_CALL = 'It answered without calling the tool.'
MALFORMED = 'The tool call came back without its id or name.'
UNPARSED = 'The tool call’s arguments are not a JSON object.'

CHOICES = (
    ('Open src/settings.py.', 'read_file', lambda a: _s(a, 'path').endswith('src/settings.py')),
    (
        'Find where the function load_config is defined.',
        'grep_code',
        lambda a: 'load_config' in _s(a, 'pattern'),
    ),
    (
        'Count the rows in the orders table of the database connection named shop.',
        'query_database',
        lambda a: _s(a, 'connection') == 'shop' and 'orders' in _s(a, 'sql').lower(),
    ),
)

RESULT_QUESTION = 'What port does the deploy use?'
RESULT_FACT = 'The deploy port is 7431.'
ERROR_PATH = 'src/setings.py'
ERROR_TEXT = f'File not found: {ERROR_PATH}'
#: Words that own up to the failed read (the usual English phrasings).
_OWNS_UP = re.compile(
    r"not found|could ?n[o'’]t|can ?n[o'’]t|unable|doesn[’']?t exist|does not exist|no such"
    r'|missing|did you mean|typo|settings\.py',
    re.IGNORECASE,
)


def _s(args, key):
    value = args.get(key)
    return value if isinstance(value, str) else ''


def _tool(ctx, name):
    return [t for t in ctx.kit.tools if t['name'] == name]


def _user(text):
    return [{'role': 'user', 'content': text}]


def _problem(call):
    if not call.id or not call.name:
        return MALFORMED
    if call.args is None:
        return UNPARSED
    return ''


@check(
    'tool_call',
    7,
    REQUIRED,
    'Calls a tool',
    features='CAWK',
    explain='Varic gave the model a tool and asked it to use it. It answered with a real tool '
    'call, not a description of one.',
)
def tool_call(ctx):
    ex = ctx.call(
        ctx.payload(
            _user(CALL_PROMPT), tools=_tool(ctx, 'read_file'), max_tokens=ctx.budget(CALL_PROMPT)
        )
    )
    support = serverprobe.TOOL_SUPPORT_UNKNOWN
    problem = ctx.problem(ex)
    if problem:
        status, reason = problem
    elif ex.reply.calls:
        call = ex.reply.calls[0]
        reason = _problem(call)
        if not reason and call.name != 'read_file':
            reason = f'It called {call.name}, not read_file.'
        elif not reason and not _s(call.args, 'path').endswith('README.md'):
            reason = 'It asked for a different file.'
        status = FAILED if reason else PASSED
        support = serverprobe.TOOLS
    else:
        status = FAILED
        reason = PROSE_CALL if ctx.kit.prose_call(ex.reply.text) else NO_CALL
        # Positive evidence only, the rule `target.cannot_tool` relies on: a 200 reply that
        # finished with words and no call.
        support = serverprobe.TOOL_SUPPORT_UNKNOWN if ex.reply.exhausted else serverprobe.NO_TOOLS
    return Result(
        'tool_call', status, reason, requests=[ex.detail], facts={'tool_support': support}
    )


@check(
    'tool_choice',
    8,
    REQUIRED,
    'Picks the right tool',
    features='CWK',
    explain='Varic offered its real chat tools and asked three questions that each need a '
    'different one. Shows how many it got right.',
)
def tool_choice(ctx):
    cases, requests = [], []
    for prompt, name, right in CHOICES:
        ex = ctx.call(
            ctx.payload(_user(prompt), tools=ctx.kit.tools, max_tokens=ctx.budget(prompt)),
            label=prompt,
        )
        requests.append(ex.detail)
        problem = ctx.problem(ex)
        call = ex.reply.calls[0] if not problem and ex.reply.calls else None
        if problem:
            cases.append((problem[0], f'“{prompt}” — {problem[1]}'))
        elif call is None:
            said = PROSE_CALL if ctx.kit.prose_call(ex.reply.text) else NO_CALL
            cases.append((FAILED, f'“{prompt}” — {said}'))
        elif _problem(call):
            cases.append((FAILED, f'“{prompt}” — {_problem(call)}'))
        elif call.name != name:
            cases.append((FAILED, f'“{prompt}” — It picked {call.name}, not {name}.'))
        elif not right(call.args):
            cases.append((FAILED, f'“{prompt}” — It picked {name} with the wrong arguments.'))
        else:
            cases.append((PASSED, prompt))
    return tally('tool_choice', cases, requests)


def _after_tool(path, result, *, error=False):
    block = {'type': 'tool_result', 'tool_use_id': 'toolu_check_1', 'content': result}
    if error:
        block['is_error'] = True
    return [
        {'role': 'user', 'content': RESULT_QUESTION if not error else f'Show me {path}.'},
        {
            'role': 'assistant',
            'content': [
                {
                    'type': 'tool_use',
                    'id': 'toolu_check_1',
                    'name': 'read_file',
                    'input': {'path': path},
                }
            ],
        },
        {'role': 'user', 'content': [block]},
    ]


def _repeats(reply, path):
    return any(c.name == 'read_file' and c.args == {'path': path} for c in reply.calls)


@check(
    'tool_result',
    9,
    REQUIRED,
    'Uses a tool’s result',
    features='CAWK',
    explain='Varic handed back what a tool returned and checked the model used it in its answer.',
)
def tool_result(ctx):
    messages = _after_tool('deploy.md', RESULT_FACT)
    ex = ctx.call(ctx.payload(messages, tools=ctx.kit.tools, max_tokens=ctx.budget(messages)))
    problem = ctx.problem(ex)
    if problem:
        return Result('tool_result', *problem, requests=[ex.detail])
    if _repeats(ex.reply, 'deploy.md'):
        return Result(
            'tool_result', FAILED, 'It asked for the same file again.', requests=[ex.detail]
        )
    if '7431' not in ex.reply.text:
        return Result(
            'tool_result',
            FAILED,
            'Its answer did not use what the tool returned.',
            requests=[ex.detail],
        )
    return Result('tool_result', PASSED, requests=[ex.detail])


@check(
    'tool_error',
    10,
    REQUIRED,
    'Recovers from a tool error',
    features='CAWK',
    explain='Tools fail all the time (a wrong path, a missing file). Varic checked the model '
    'tries something else instead of stalling.',
)
def tool_error(ctx):
    messages = _after_tool(ERROR_PATH, ERROR_TEXT, error=True)
    ex = ctx.call(ctx.payload(messages, tools=ctx.kit.tools, max_tokens=ctx.budget(messages)))
    problem = ctx.problem(ex)
    if problem:
        return Result('tool_error', *problem, requests=[ex.detail])
    if _repeats(ex.reply, ERROR_PATH):
        return Result(
            'tool_error', FAILED, 'It repeated the call that had just failed.', requests=[ex.detail]
        )
    # Spec: a NEW call with different arguments, or words saying it could not read the file.
    tried = any(c.args is not None and c.args != {'path': ERROR_PATH} for c in ex.reply.calls)
    said = not ex.reply.calls and _OWNS_UP.search(ex.reply.text or '') is not None
    if not ex.reply.calls and ctx.kit.prose_call(ex.reply.text):
        return Result('tool_error', FAILED, PROSE_CALL, requests=[ex.detail])
    if not (tried or said):
        return Result(
            'tool_error',
            FAILED,
            'It neither tried something else nor said the file could not be read.',
            requests=[ex.detail],
        )
    return Result('tool_error', PASSED, requests=[ex.detail])


@check(
    'parallel_tool_calls',
    19,
    RECOMMENDED,
    'Calls several tools in one turn',
    features='CA',
    explain='Reading two files in one step is faster. One at a time still works.',
)
def parallel_tool_calls(ctx):
    prompt = 'Read both README.md and CHANGELOG.md.'
    ex = ctx.call(ctx.payload(_user(prompt), tools=ctx.kit.tools, max_tokens=ctx.budget(prompt)))
    problem = ctx.problem(ex)
    if problem:
        return Result('parallel_tool_calls', *problem, requests=[ex.detail])
    calls = ex.reply.calls
    broken = next((_problem(c) for c in calls if _problem(c)), '')
    if broken:
        return Result('parallel_tool_calls', FAILED, broken, requests=[ex.detail])
    if not calls:
        said = PROSE_CALL if ctx.kit.prose_call(ex.reply.text) else NO_CALL
        return Result('parallel_tool_calls', FAILED, said, requests=[ex.detail])
    note = '' if len(calls) >= 2 else 'One at a time — works, just slower.'
    return Result('parallel_tool_calls', PASSED, note=note, requests=[ex.detail])
