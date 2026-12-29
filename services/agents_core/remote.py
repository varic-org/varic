"""Commands that run on another computer over ssh, and which commands a person's allow rules cover
when a line names paths outside the working folder. A path inside an ssh command is on the server,
so what is asked there is about the server, never about this computer's folders."""

import fnmatch
import re

from . import shell

WHY = 'runs on another computer'
CHANGES = 'may change something on another computer'
OUTSIDE = 'outside the working folder'
#: The rule one "always" on an ssh card saves: commands that only look, on that server.
SERVER = 'server:'

HOST = re.compile(r'(?:\w[\w.-]*@)?\w[\w.-]*', re.A)
#: The ssh options that change nothing about where a command runs or what runs on this computer
#: (ProxyCommand, -F, -L, ... do).
FLAGS = re.compile(r'-[46CTtnqv]+')
SETTING = re.compile(
    r'(?:(?:ConnectTimeout|ConnectionAttempts|ServerAliveInterval|ServerAliveCountMax)=\d+'
    r'|BatchMode=(?:yes|no)|LogLevel=[a-z]+\d?)',
    re.I,
)
#: ssh still reads options after the server's name, so the command must plainly start as one.
STARTS = re.compile(r'[\w./]', re.A)
#: Shell words before a command that change nothing about what it runs.
KEYWORDS = frozenset('then do else elif if while until ! { } time'.split())

QUOTED = re.compile(r'\\\n|\'[^\']*\'|"(?:[^"\\]|\\.)*"', re.S)
QUIET = re.compile(r'(?:\d*>&\d+|(?:\d*|&)>>?[ \t]*/dev/null)(?=[\s;|&)]|$)')
UNPLAIN = re.compile(r'[\'"`\\#<>\0]|\$[(\1]')


def commands(text):
    """The commands of a line that is plainly read: [words, ...]. None when it substitutes,
    redirects to or from a file, escapes, comments, or hands text to a shell."""
    if '\0' in text or '\1' in text:
        return None
    hidden = []

    def hide(m):
        if m[0] == '\\\n':
            return ''
        hidden.append(m[0][0] == '"' and ('`' in m[0] or '$(' in m[0]))
        return '\1'

    rest = QUOTED.sub(hide, text)
    if any(hidden) or UNPLAIN.search(QUIET.sub(' ', rest)):
        return None
    try:
        top, inner = shell.split(text)
    except shell.TooDeep:
        return None
    out = [c for p in top for c in p]
    return None if inner or any(shell.payload(c) is not None for c in out) else out


def server(words):
    """(the server an `ssh` command runs on, the command line it runs there), None for any other
    command or one whose options could do more than that."""
    words = list(words)
    while words and words[0] in KEYWORDS:
        words.pop(0)
    if not words or words.pop(0) != 'ssh':
        return None
    while words and words[0].startswith('-'):
        flag = words.pop(0)
        if flag == '-o':
            flag = f'-o{words.pop(0) if words else ""}'
        if not (FLAGS.fullmatch(flag) or (flag[:2] == '-o' and SETTING.fullmatch(flag[2:]))):
            return None
    if not words or not HOST.fullmatch(words[0]):
        return None
    return (words[0], ' '.join(words[1:])) if not words[1:] or STARTS.match(words[1]) else None


def asks(allowed, found, risk):
    """For what `server` found: (why it asks, the kind one "always" allows). A command that may
    change something (`risk` says why it asks) is never part of that kind."""
    name, line = found
    if why := risk(line):
        return why, None
    return ('', None) if SERVER + name in allowed else (WHY, SERVER + name)


def _ssh(words):
    """An ssh command however it is spelled (`sudo ssh`, `/usr/bin/ssh`)."""
    program = shell.bare(words)[:1]
    return bool(program) and program[0].split('/')[-1] == 'ssh'


def changes(text, runs, risk):
    """Whether a line runs something over ssh that may change the server: it asks, whatever
    path it names or does not."""
    if not any(_ssh(c) for c in runs):
        return False
    line = commands(text)
    found = [server(c) for c in line or [] if _ssh(c)]
    return not found or any(f is None or risk(f[1]) for f in found)


def beyond(allowed, text, leaves, risk):
    """For a line that names a path outside the working folder or may change a server: (why it
    asks, what one "always" allows), ('', []) when the person's `allowed` patterns cover every
    command that does. `leaves(words)` says whether one command names such a path."""
    line = commands(text)
    if line is None:
        return OUTSIDE, []
    kinds = []
    for words in line:
        far = server(words)
        if not (leaves(words) or (risk(far[1]) if far else _ssh(words))):
            continue
        said = [' '.join(words), *([text] if len(line) == 1 else [])]
        if any(fnmatch.fnmatchcase(s, p) for s in said for p in allowed):
            continue
        why, kind = asks(allowed, far, risk) if far else (OUTSIDE, None)
        if kind:
            kinds.append(kind)
        elif why:
            return why, []
    return (WHY, list(dict.fromkeys(kinds))) if kinds else ('', [])
