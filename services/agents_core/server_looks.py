"""Whether a command line sent to a server over ssh only looks. Named one by one: what is not known
to only read (a script, `docker compose exec`, a database client) may change something."""

import re

from .looks import looks
from .remote import commands

#: Programs beside `looks.LOOKS` that only report on a server, whatever they are given.
REPORTS = frozenset('ps free uptime id nproc lscpu lsblk'.split())
DOCKER = frozenset('ps logs images inspect stats top version info port diff'.split())
COMPOSE = frozenset('ps logs images top version ls port'.split())
#: The options before a compose command that take a value.
COMPOSE_TAKES = ('-f', '--file', '-p', '--project-name', '--env-file', '--profile', '--project-directory')  # fmt: skip
SYSTEMCTL = frozenset('status is-active is-enabled is-failed list-units list-timers show cat'.split())  # fmt: skip
#: `journalctl` also deletes logs (`--vacuum-time`), so its options are named too.
JOURNAL = re.compile(
    r'-[unfrpxebkoq]\w*|--(?:no-pager|since|until|unit|lines|follow|output|priority|boot|reverse)(?:=.*)?'
)
ZONE = re.compile(r'TZ=[\w/+-]+', re.A)
#: `date` sets the clock with any other argument.
DATE = re.compile(r'\+.*|-u|-R|-I\w*|--utc', re.S)


def _compose(args):
    while args and args[0].startswith('-'):
        takes = args[0] in COMPOSE_TAKES
        if not takes and args[0].split('=')[0] not in COMPOSE_TAKES:
            return False
        args = args[2:] if takes else args[1:]
    return bool(args) and args[0] in COMPOSE


def _reads(words):
    while words and ZONE.fullmatch(words[0]):
        words = words[1:]
    if not words:
        return True
    name, args = words[0], words[1:]
    if name == 'date':
        return all(DATE.fullmatch(w) for w in args)
    if name == 'docker':
        return _compose(args[1:]) if args[:1] == ['compose'] else args[:1] != [] and args[0] in DOCKER  # fmt: skip
    if name == 'docker-compose':
        return _compose(args)
    if name == 'systemctl':
        args = [w for w in args if w != '--no-pager']
        return args[:1] != [] and args[0] in SYSTEMCTL
    if name == 'journalctl':
        return all(JOURNAL.fullmatch(w) for w in args if w.startswith('-'))
    # A path may be anyone's program under a known name.
    return name in REPORTS or ('/' not in name and looks(words))


def reads(line):
    """Every command of `line` only looks. A `$` or `{` outside quotes may become anything, on
    either computer, so a line with one is not known to."""
    line = line.strip()
    if not line or '$' in line or '{' in re.sub(r"'[^']*'|\"[^\"]*\"", '', line):
        return False
    found = commands(line)
    return bool(found) and all(_reads(words) for words in found)
