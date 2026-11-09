"""What a command really runs: the program's name, the commands a wrapper hands on, and what
aims a container tool somewhere else.

Split from `classify.py` at the 500-line wall, at its one seam that judges nothing: these read
an argv and return its parts. A leaf -- it imports the tables and nothing else of the family.
`classify` re-exports every name, so call sites did not move.
"""

from __future__ import annotations

import os
import shlex

from setup_core.classify_rules import CONTAINER_RUNTIMES, FIND_EXEC, STEERS, WRAPPERS


def _program(argv: list) -> str:
    """The bare program name: `/usr/local/bin/npm` and `npm` classify identically."""
    if not argv:
        return ''
    return os.path.basename(str(argv[0]).strip())


def nested(argv) -> list:
    """`argv` and every command it runs, through any depth of wrapper (`timeout 60 env X=1
    docker ...` is three commands). The one unwrapping every check reads."""
    tokens = [str(a) for a in argv or []]
    out = [tokens]
    for inner in unwrap(tokens)[1]:
        out += nested(inner)
    return out


#: Flags that aim a container tool at another daemon, context or compose project.
_AIMS = frozenset({'-H', '--host', '--context', '-p', '--project-name'})
#: The other options that take a value before the verb, so the verb is found after them.
_BEFORE_VERB = frozenset(
    '-f --file --profile --env-file --project-directory --ansi --progress --config --log-level '
    '-l --parallel -c'.split()
)


def _aimed(command: list) -> list:
    """The flags of one container command that aim it elsewhere, as typed."""
    args, found = command[1:], []
    for i, t in enumerate(args):
        name, eq, _value = t.partition('=')
        if name in _AIMS:
            found.append(t if eq else ' '.join(args[i : i + 2]))
        elif not t.startswith('-') and t != 'compose':
            if i == 0 or args[i - 1] not in _AIMS | _BEFORE_VERB:
                break
    if args[:2] == ['context', 'use']:
        found.append(' '.join(args[:3]))
    return found


def steered(argv) -> list:
    """What aims a container command somewhere other than this project's own containers, as
    typed, or []: an `env` assignment in front of it at any depth of wrapper (`DOCKER_HOST=`,
    `DOCKER_CONTEXT=`, `COMPOSE_PROJECT_NAME=`), or its own flag (`-H`, `--context`, `-p`,
    `context use`)."""
    envs, flags, container = [], [], False
    for command in nested(argv):
        program = _program(command)
        if program == 'env':
            envs += [t for t in unwrap(command)[0][1:] if STEERS.match(t)]
        elif program in CONTAINER_RUNTIMES:
            container = True
            flags += _aimed(command)
    return envs + flags if container else []


def unwrap(argv: list) -> tuple[list, list]:
    """`(outer, inners)`: a wrapper's own argv, and the commands it runs (`env X=1 brew install`
    runs `brew install`; `find . -exec rm {} ;` runs `rm {}`). `inners` is empty when `argv`
    wraps nothing."""
    tokens = [str(a) for a in argv or []]
    program = _program(tokens)
    if program == 'find':
        outer, inners, i = [tokens[0]], [], 1
        while i < len(tokens):
            if tokens[i] in FIND_EXEC:
                j = i + 1
                while j < len(tokens) and tokens[j] not in (';', '\\;', '+'):
                    j += 1
                if tokens[i + 1 : j]:
                    inners.append(tokens[i + 1 : j])
                i = j + 1
            else:
                outer.append(tokens[i])
                i += 1
        return outer, inners
    if program not in WRAPPERS:
        return tokens, []
    valued, positional = WRAPPERS[program]
    i = 1
    while i < len(tokens):
        t = tokens[i]
        if program == 'env' and t in ('-S', '--split-string') and i + 1 < len(tokens):
            # The string is split and read as env's own tail: its assignments first.
            split = shlex.split(tokens[i + 1]) + tokens[i + 2 :]
            n = next((k for k, s in enumerate(split) if '=' not in s), len(split))
            return tokens[:i] + split[:n], [split[n:]] if split[n:] else []
        if t == '--':
            i += 1
            while program == 'env' and i < len(tokens) and '=' in tokens[i]:
                i += 1
            break
        if t.startswith('-') and len(t) > 1:
            i += 2 if t in valued else 1
        elif program == 'env' and '=' in t:
            i += 1
        else:
            break
    i += positional
    if i >= len(tokens):
        return tokens, []
    return tokens[:i], [tokens[i:]]
