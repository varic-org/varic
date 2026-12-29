import fnmatch
import json
import posixpath
import re
import shlex
from pathlib import Path

from credentials_core.secret_shapes import SHAPE

from . import posts, remote, server_looks, shell
from .looks import GIT_LOOKS, HARMLESS, LOOKS, looks, writes

ACTIONS = ('allow', 'ask', 'block')

KINDS = {'read': 'read', 'ls': 'read', 'find': 'read', 'grep': 'read', 'Read': 'read',
         'Glob': 'read', 'Grep': 'read', 'LS': 'read', 'write': 'edit', 'edit': 'edit',
         'Write': 'edit', 'Edit': 'edit', 'MultiEdit': 'edit', 'NotebookEdit': 'edit',
         'apply_patch': 'edit', 'bash': 'shell', 'powershell': 'shell', 'Bash': 'shell',
         'shell': 'shell', 'exec_command': 'shell', 'local_shell': 'shell',
         'WebFetch': 'web', 'WebSearch': 'web'}  # fmt: skip
KIND_WORDS = ('read', 'edit', 'shell', 'web')

#: How much of a source READ's arguments its subject keeps. A change's are kept whole.
SOURCE_ARGS = 300
WATCH = 'starts reading every message in a channel'  # a chat app's watch tool

ALWAYS = [
    {'pattern': 'git push *--force*', 'action': 'ask', 'why': 'rewrites shared history'},
    {'pattern': 'git push *-f*', 'action': 'ask', 'why': 'rewrites shared history'},
    {'pattern': '*rm -rf .git*', 'action': 'ask', 'why': 'deletes the repository'},
    {'pattern': 'file:*.env', 'action': 'ask', 'why': 'secrets file'},
    {'pattern': 'file:*id_rsa*', 'action': 'ask', 'why': 'private key'},
    {'pattern': 'file:*.pem', 'action': 'ask', 'why': 'private key'},
]
DEFAULTS = [
    {'pattern': 'git push*', 'action': 'ask', 'why': 'publishes commits'},
    {'pattern': '*rm -rf *', 'action': 'ask', 'why': 'deletes files recursively'},
    {'pattern': '*npm publish*', 'action': 'ask', 'why': 'publishes a package'},
    *(
        {'pattern': f'*| {sh}{end}', 'action': 'ask', 'why': 'runs a downloaded script'}
        for sh in ('sh', 'bash')
        for end in ('', ' *')
    ),
    {'pattern': 'gh *', 'action': 'ask', 'why': 'acts on GitHub'},
    {'pattern': 'github: [!G]*', 'action': 'ask', 'why': 'changes something on GitHub'},
    {'pattern': 'schedule: repeat *', 'action': 'ask', 'why': 'runs the agent again and again'},
    *({'pattern': f'{app}: watch *', 'action': 'ask', 'why': WATCH} for app in ('slack', 'teams')),
    *(
        {'pattern': f'{app}: post *', 'action': 'ask', 'why': posts.WHY}
        for app in ('slack', 'teams')
    ),
]
LONGEST = 100_000
MOST = 1000


PATHS = re.compile(
    r'(?<!\w)[A-Za-z]:[\\/][^\s\'"|;&<>]*|~[\\/][^\s\'"|;&<>]*|(?:\.\.[\\/])+[^\s\'"|;&<>]*'
    r'|\$\{?HOME\}?/[^\s\'"|;&<>]*|(?<![\w:/.$}=*?\]-])/[^\s\'"|;&<>]*'
)
# The files a codex patch touches: `*** Add File: a.py`, `*** Move to: b.py`, ... (codex trims
# the line first, so an indented header counts too)
PATCH = re.compile(r'^[^\S\n]*\*\*\* (?:(?:Add|Update|Delete) File|Move to): ([^\n]*)', re.M)
APPLY = ('apply_patch', 'applypatch', 'apply-patch')


def _shell(args):
    cmd = args.get('command') or args.get('cmd') or ''
    cmd = (shlex.join(cmd) if isinstance(cmd, list) else str(cmd)).strip()
    try:
        top, inner = shell.split(cmd)
    except shell.TooDeep:
        return cmd, cmd, None, _files(cmd)
    lone = top[0][0] if len(top) == 1 and len(top[0]) == 1 else []
    whole = shell.payload(lone) if lone else None
    runs = top + inner
    words = '\n'.join(w for p in runs for c in p for w in c)
    return cmd, cmd if whole is None else whole.strip(), runs, _files(f'{cmd}\n{words}')


def _files(text):
    return [f'file:{p}' for p in dict.fromkeys(p.strip() for p in PATCH.findall(text)) if p]


def _subjects(tool, args):
    kind = KINDS.get(tool, 'other')
    if tool == 'apply_patch':
        patch, files = _patch(args)
        texts = files or [patch]
        return kind, '\n'.join(texts), texts
    args = args if isinstance(args, dict) else {}
    if kind == 'shell':
        cmd, whole, runs, files = _shell(args)
        runs = runs or []
        parts = [' | '.join(' '.join(c) for c in p) for p in runs if len(p) > 1]
        parts += [' '.join(c) for p in runs for c in p if shell.payload(c) is None]
        return kind, cmd, list(dict.fromkeys([whole, *(t for t in parts if t.strip()), *files]))
    varic = varic_name(tool)
    if varic == 'github':
        text = f'github: {str(args.get("method") or "GET").upper()} {args.get("path") or ""}'
        return kind, text, [text]
    if varic == 'push_to_pull_request':
        text = f'github: push to pull request {args.get("pull_request") or ""}'
        return kind, text, [text]
    if varic == 'run_in_background' and (args.get('action') or 'start') == 'start':
        return _subjects('bash', {'command': str(args.get('command') or '')})
    if varic == 'schedule_run':
        action, when = args.get('action') or 'add', str(args.get('when') or '').strip()
        once = when.lower().startswith('in ') or (when[:1].isdigit() and ' ' not in when)
        text = (f'schedule: {"once" if once else "repeat"} {when}: {args.get("prompt") or ""}'
                if action == 'add' else f'schedule: {action} {args.get("id") or ""}'.rstrip())  # fmt: skip
        return kind, text, [text]
    if varic in SOURCE_DOORS:
        return kind, *_source_subjects(varic, args)
    if varic == 'query_database':  # a database, always read-only: a read's subject
        sql = SHAPE.sub('[redacted]', str(args.get('sql') or ''))
        head = f'database: {args.get("connection") or ""}'
        text = f'{head} {cut(sql, SOURCE_ARGS)}'
        return kind, text, list(dict.fromkeys([text, f'{head} {sql}']))
    if varic in ('web_search', 'web_fetch'):  # Varic's own web tools: the kind `web` rules name
        if varic == 'web_fetch':
            text = f'web: fetch {SHAPE.sub("[redacted]", str(args.get("url") or ""))}'
        else:
            queries = args.get('queries', args.get('query')) or []
            queries = [queries] if isinstance(queries, str) else queries
            text = f'web: search {" | ".join(str(q) for q in queries)}'
        return 'web', text, [text]
    if varic in posts.TOOLS:
        text, matched = posts.shown(varic, args)
        return kind, text, [matched]
    if varic in ('slack_watch', 'teams_watch'):
        where = args.get('channel') or 'this channel'
        text = f'{varic.split("_")[0]}: watch {where}: {args.get("job") or ""}'
        return kind, text, [text]
    path = args.get('file_path') or args.get('path') or args.get('notebook_path') or ''
    text = f'file:{path}' if path else json.dumps(args)
    return kind, text, [text]


def varic_name(tool):
    """One of Varic's own tools by its own name, whatever the harness calls it
    (`mcp__varic__github`, `varic.github`, `github`)."""
    return tool.split('__')[-1].rsplit('.', 1)[-1]


SOURCE_DOORS = ('source_call', 'source_change')


def cut(text, at):
    return text if len(text) <= at else f'{text[:at]}… ({len(text) - at} more characters)'


def _source_subjects(varic, given):
    """(what the card shows, the subjects rules match). `args` is already the object the tool
    runs with (`varic_tools.read_input`). A change is also matched as a read of its source, so a
    rule blocking `source: Sentry *` blocks its changes too."""
    head = f'{given.get("source") or ""} {given.get("tool") or ""}'
    said = SHAPE.sub('[redacted]', json.dumps(given.get('args') or {}, sort_keys=True))
    if varic == 'source_change':
        text = f'source change: {head} {said}'
        return text, [text, f'source: {head} {said}']
    text = f'source: {head} {cut(said, SOURCE_ARGS)}'
    # The card shows the cut text; rules also see the whole, so padding cannot hide content.
    return text, list(dict.fromkeys([text, f'source: {head} {said}']))


def subjects(tool, args):
    kind, _, texts = _subjects(tool, args)
    return kind, texts


def _patch(args):
    patch = str(
        (args.get('command') or args.get('input') if isinstance(args, dict) else args) or ''
    )
    return patch, _files(patch)


def subject(tool, args):
    """(kind, what an approval card shows): a command exactly as the harness runs it (the patch
    inside it is there to read), else the subjects one per line."""
    return _subjects(tool, args)[:2]


def _unread(tool, args):
    patch = 'cannot tell which files this patch changes'
    if tool == 'apply_patch':
        return '' if _patch(args)[1] else patch
    if KINDS.get(tool) != 'shell' or not isinstance(args, dict):
        return ''
    _, _, runs, files = _shell(args)
    if runs is None:
        return 'too deeply nested to read'
    return patch if not files and any(_applies(c) for p in runs for c in p) else ''


def _applies(words):
    """A command that applies a codex patch: `apply_patch`, or codex run as it."""
    words = shell.bare(w.replace('\\', '') for w in words)
    name = re.split(r'[\\/]', words[0])[-1].lower().removesuffix('.exe') if words else ''
    return name in APPLY or (name == 'codex' and '--codex-run-as-apply-patch' in words)


#: Programs whose first plain word is a pattern or a script, not a file.
SEARCHES = ('grep', 'egrep', 'fgrep', 'rg', 'ag', 'sed', 'awk')


def _named(words):
    """A command's words without the pattern a search or `sed` is given (`grep /api/ src`,
    `sed s/a/b/ f`): the word after each `-e`, else (with no `-f` file of patterns) the first that is not an option."""
    bare = shell.bare(words)
    if not bare or re.split(r'[\\/]', bare[0])[-1] not in SEARCHES:
        return words
    rest, out = bare[1:], [bare[0]]
    given = '-e' in rest or '-f' in rest  # then no plain word is the pattern
    for i, w in enumerate(rest):
        if given and i and rest[i - 1] == '-e':
            continue
        if not given and w and not w.startswith('-'):
            return out + rest[i + 1 :]
        out.append(w)
    return out


def named(tool, args):
    """(kind, the paths a file tool or a command names). A command's are in the words of each
    command it runs, never in a heredoc it only writes or feeds a program."""
    kind, texts = subjects(tool, args)
    files = [t[5:] for t in texts if t.startswith('file:')]
    if kind != 'shell':
        return kind, files if kind in ('read', 'edit') else []
    runs = _shell(args)[2] if isinstance(args, dict) else None
    said = [t for t in texts if not t.startswith('file:')]
    if runs is not None:
        said = [' '.join(_named(c)) for p in runs for c in p]
    return kind, [p for t in said for p in PATHS.findall(t)] + files


def outside(tool, args, folder, reads=(), near=None):
    """Whether a file tool's path, or a path a command names, leaves `folder` (relative paths
    are inside it; a read may also be in `reads`; a read or a command may also be in `near`,
    the project folder a worktree belongs to, where its installed dependencies are). A command
    can still reach a file without naming it: only a sandbox stops that."""
    if _unread(tool, args):
        return True
    kind, paths = named(tool, args)
    root = Path(folder).resolve()
    roots = [root, *(Path(r).resolve() for r in reads if kind == 'read')]
    if near and kind != 'edit':
        roots.append(Path(near).resolve())
    for p in paths:
        if p in HARMLESS:
            continue
        p = re.sub(r'^\$\{?HOME\}?', '~', p)
        path = (root / Path(p).expanduser()).resolve()  # an absolute path replaces root
        if not any(path == r or r in path.parents for r in roots):
            return True
    return False


def _plain(text):
    """What a name means, for ask and block rules. A file as Windows opens it: `C.ENV`, `b.env.`,
    `d.env::$DATA`, `f.env/.` and `keys.\\a.pem` are `c.env`, `b.env`, `d.env`, `f.env` and
    `keys/a.pem`. A command as it runs: `GIT_DIR=x sudo g\\it push` is `git push`."""
    if not text.startswith('file:'):
        return ' '.join(shell.bare(text.replace('\\', '').split())).lower()
    path = text[5:].replace('\\', '/')
    drive, rest = (path[:2], path[2:]) if re.match(r'[A-Za-z]:', path) else ('', path)
    rest = re.sub(r':[^/]*$', '', posixpath.normpath(rest)) if rest else rest
    parts = [p if p in ('.', '..') else p.rstrip('. ') for p in rest.split('/')]
    return 'file:' + (drive + '/'.join(parts)).lower()


def _match(rule, kind, text):
    pattern, text = rule['pattern'], text.strip()
    if pattern in KIND_WORDS:
        return kind == pattern
    if fnmatch.fnmatchcase(text, pattern):
        return True
    if rule['action'] == 'allow' or text.startswith('file:') != pattern.startswith('file:'):
        return False
    wanted = pattern.replace('\\', '/') if text.startswith('file:') else pattern
    return fnmatch.fnmatchcase(_plain(text), wanted.lower())


#: Pi tools that only run other tools: each call a script makes is judged on its own.
CONTAINERS = ('codemode', 'tool_search')


def decide(rules, tool, args):
    """('allow' | 'ask' | 'block', why, the matched pattern): the strictest over every subject (a
    patch's files, a command's commands)."""
    if tool in CONTAINERS:
        return 'allow', '', ''
    kind, shown, texts = _subjects(tool, args)
    rules = rules or []
    layers = ((ALWAYS, 'always'), (rules, 'yours'), (DEFAULTS, 'default'))
    if kind == 'shell' and exact(rules, shown):
        layers = ((ALWAYS, 'always'), ([r for r in rules if r.get('action') == 'block'], 'yours'))
    found = max((_decide(layers, kind, t) for t in texts), key=lambda d: ACTIONS.index(d[0]))
    if found[0] == 'allow' and (why := _unread(tool, args)):
        return 'ask', why, ''
    return found


def _decide(layers, kind, text):
    for layer, source in layers:
        for rule in layer:
            if _match(rule, kind, text):
                why = rule.get('why') or ('your rule' if source == 'yours' else '')
                return rule['action'], why, rule['pattern']
    return 'allow', '', ''


EDITS, RUNS = 'changes a file', 'runs a command'
#: Programs a command is named by with its second word (`npm test`, `git commit`).
TWO_WORDS = frozenset(
    'git npm npx pnpm yarn bun cargo go docker make uv pip pip3 poetry gradle mvn bundle rails '
    'composer dotnet deno'.split()
)
#: Programs one "always" never allows as a kind: only the exact command it was asked for.
NO_KIND = frozenset(
    'rm rmdir sudo doas dd chmod chown kill pkill killall curl wget ssh scp eval sh bash zsh '
    'xargs source . mv cp ln tee truncate install rsync nc ncat osascript'.split()
)
#: Programs that run what they are handed: a kind only with the module or file they run.
RUNNERS = frozenset('python python3 node perl ruby php'.split())
#: Tools that type into a command already running.
FEEDS = ('write_stdin',)


def _kind_of(bare):
    """The kind of command one "always" allows (`npm test`, `pytest`), None when only the exact
    command may be."""
    name = re.split(r'[\\/]', bare[0])[-1]
    if name in NO_KIND or name in LOOKS or shell.SHELL.fullmatch(name):
        return None  # a program that looks asked because it writes: this once
    if name in RUNNERS:
        if bare[1:2] == ['-m'] and len(bare) > 2:
            return ' '.join(bare[:3])
        return ' '.join(bare[:2]) if len(bare) > 1 and not bare[1].startswith('-') else None
    if name == 'git' and bare[1:2] and bare[1] in GIT_LOOKS:
        return None
    if name in TWO_WORDS:
        return ' '.join(bare[:2]) if len(bare) > 1 and not bare[1].startswith('-') else None
    return bare[0]


def asks(rules_, tool, args):
    """For a chat that asks before every change: (why, kinds), ('', []) when the call runs unasked. An edit asks until edits are allowed; a command
    asks unless each command in it only looks or is of a kind the person allowed. `kinds` is what
    one "always" allows (`edit`, or each command's kind); [] when only this call may be."""
    kind, shown, texts = _subjects(tool, args)
    allowed = [r['pattern'] for r in rules_ or [] if r.get('action') == 'allow']
    fits = lambda text: any(p == kind or fnmatch.fnmatchcase(text, p) for p in allowed)  # noqa: E731
    if kind == 'edit':
        return ('', []) if all(fits(t) for t in texts) else (EDITS, ['edit'])
    if tool in FEEDS and 'shell' not in allowed:
        return RUNS, []
    if kind != 'shell' or 'shell' in allowed or exact(rules_, shown):
        return '', []
    runs = _shell(args)[2] if isinstance(args, dict) else None
    if runs is None:
        return RUNS, []
    kinds, plain = [], remote.commands(_shell(args)[1]) is not None
    for words in (c for p in runs for c in p):
        bare = shell.bare(words)
        if not bare or shell.payload(words) is not None or looks(words):
            continue  # a shell handed text: the commands inside it are judged themselves
        if fits(' '.join(bare)) and not writes(words):
            continue
        if found := remote.server(words) if plain else None:
            why, server = remote.asks(allowed, found, _risk)
            if why:
                kinds.append(server)
            continue
        kinds.append(None if writes(words) else _kind_of(bare))
    if not kinds:
        return '', []
    return RUNS, [] if None in kinds else list(dict.fromkeys(kinds))


def allows(kinds):
    """The rules one "always" saves for a card's `kinds`: every edit, looking on a server, posts
    in a channel, or each kind of command with whatever follows it."""
    out = []
    for k in kinds:
        if k == 'edit':
            out.append({'pattern': 'edit', 'action': 'allow'})
        elif to := posts.of_kind(k):
            out.append({'pattern': _literal(posts.subject(*to)), 'action': 'allow'})
        elif isinstance(k, str) and k.startswith(remote.SERVER):
            out.append({'pattern': _literal(k), 'action': 'allow'})
        elif isinstance(k, str) and k.strip():
            out += [{'pattern': _literal(k), 'action': 'allow'},
                    {'pattern': f'{_literal(k)} *', 'action': 'allow'}]  # fmt: skip
    return out


def always(text, decision):
    """The rules an `always` answer to a card saves: one per file of a patch, else its text. Each
    matches only that subject: a `[`, `]`, `*` or `?` in it is not a wildcard, and a subject that
    reads as a kind (`shell`) is not the whole kind. None for an empty or too long subject."""
    if not text.strip() or len(text) > LONGEST:
        return []
    lines = text.split('\n')
    patterns = lines if all(line.startswith('file:') for line in lines) else [text]
    action = 'allow' if decision == 'allow' else 'block'
    return [{'pattern': _literal(p), 'action': action} for p in patterns]


def _risk(line):
    """Why a command line sent to a server asks although the server is allowed, '' when it only
    looks."""
    action, why, _ = decide([], 'bash', {'command': line})
    if action != 'allow':
        return why
    return '' if server_looks.reads(line) else remote.CHANGES


def changes_server(tool, given):
    if KINDS.get(tool) != 'shell' or not isinstance(given, dict):
        return False
    _, text, runs, _ = _shell(given)
    return remote.changes(text, [c for p in runs or [] for c in p], _risk)


def beyond(rules_, given, leaves):
    """`remote.beyond` for a shell call: a kind of tool says nothing about where it reaches, so
    only the person's allow rules for commands count."""
    _, text, _, files = _shell(given)
    allowed = [r['pattern'] for r in rules_ if r.get('action') == 'allow']
    allowed = [p for p in allowed if p not in KIND_WORDS]
    return (remote.OUTSIDE, []) if files else remote.beyond(allowed, text, leaves, _risk)


def exact(rules_, shown):
    wanted = {r['pattern'] for r in always(shown, 'allow')}
    have = {r.get('pattern') for r in rules_ if r.get('action') == 'allow'}
    return bool(wanted) and wanted <= have


def _literal(text):
    text = re.sub(r'([\[\]*?])', r'[\1]', text)
    return f'[{text[0]}]{text[1:]}' if text in KIND_WORDS else text


def from_card(card, decision):
    """The rules an `always` answer to an approval card saves: none for a card that asks each time
    (`once`), else those for its whole text (`full` when the card shows only the start)."""
    if not isinstance(card, dict) or card.get('once'):
        return []
    if card.get('kinds') and decision == 'allow':
        return allows(card['kinds'])
    text = card.get('full', card.get('text'))
    return always(text, decision) if isinstance(text, str) else []


def validate(rules):
    if not isinstance(rules, list) or any(
        not isinstance(r, dict)
        or not isinstance(r.get('pattern'), str)
        or not r['pattern'].strip()
        or len(r['pattern']) > LONGEST
        or r.get('action') not in ACTIONS
        or not isinstance(r.get('why', ''), str)
        for r in rules
    ):
        raise ValueError('Each rule needs a pattern, allow, ask or block, and any why in words.')
    if len(rules) > MOST:
        raise ValueError(f'An agent keeps at most {MOST} rules. Remove some first.')
