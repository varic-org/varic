"""Which shell commands only look: they read, and neither write a file nor run another program."""

import re

from . import shell
from .remote import KEYWORDS

HARMLESS = ('/dev/null', '/dev/stdin', '/dev/stdout', '/dev/stderr')
#: Programs that only look. A chat that asks before every command runs these unasked.
LOOKS = frozenset(
    'ls cat head tail wc grep egrep fgrep rg ag pwd echo printf which type file stat du df date '
    'whoami uname tree sort uniq cut tr diff cmp basename dirname realpath readlink true false '
    'test [ cd jq column nl od xxd sleep find'.split()
)
GIT_LOOKS = frozenset(
    'status diff log show rev-parse ls-files blame describe shortlog grep'.split()
)
FIND_ACTS = ('-delete', '-exec', '-execdir', '-ok', '-okdir', '-fprint', '-fprint0', '-fprintf', '-fls')  # fmt: skip
#: Options with which a program that looks writes a file or runs another: (letters, long names).
ACTS = {
    'sort': ('o', ('--output', '--compress-program')),
    'rg': ('', ('--pre',)),
    'tree': ('o', ()),
    'xxd': ('r', ('--revert',)),
    'file': ('C', ('--compile',)),
    'git': ('O', ('--output', '--ext-diff', '--open-files-in-pager')),
}
QUIET = re.compile(r'\d*>&\d+|(?:\d*|&)>>?/dev/null')
INTO = re.compile(r'(?:\d*|&)>>?')


def writes(words):
    """A command that sends its output into a file. The null device and another stream are not
    files; a `>` inside quotes counts, as the quotes are gone."""
    for i, w in enumerate(words):
        if '>' not in w or QUIET.fullmatch(w):
            continue
        if not (INTO.fullmatch(w) and i + 1 < len(words) and words[i + 1] in HARMLESS):
            return True
    return False


def _acts(name, args):
    letters, names = ACTS.get(name, ('', ()))
    for w in args:
        if w.startswith('--'):
            # A long option may be cut short: `--out` is `--output`.
            if len(w) > 2 and any(n.startswith(w.split('=')[0]) for n in names):
                return True
        elif w.startswith('-') and any(c in w[1:] for c in letters):
            return True
    return False


def looks(words):
    """A command that only reads: a program that looks, run as itself (no `NAME=value`, `env`
    or `xargs` before it), with no option that writes or runs, sending output to no file."""
    words = list(words)
    while words and words[0] in KEYWORDS:
        words.pop(0)
    if not words or writes(words) or shell.bare(words) != words:
        return False
    name, args = re.split(r'[\\/]', words[0])[-1], words[1:]
    if _acts(name, args):
        return False
    if name == 'git':
        while args[:1] == ['-C'] or args[:1] == ['--no-pager']:
            args = args[2:] if args[0] == '-C' else args[1:]
        return args[:1] != [] and (args[0] in GIT_LOOKS or args[:2] == ['worktree', 'list'])
    if name == 'find':
        return not any(w in FIND_ACTS for w in args)
    if name == 'uniq':
        return len([w for w in args if not w.startswith('-')]) < 2
    return name in LOOKS
