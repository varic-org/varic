"""The shared words. Leaf module: imports nothing but the stdlib, by design.

`CLASSIFIER_VERSION` is stamped into what a run records, because the classifier runs at capture
AND at replay and must agree with itself. Bump it whenever a verdict changes for any argv.

Half of this file went on 2026-09-20 with the v1 recipe artifact: the requirement kinds
(`SECRET`/`FILE`/`CONSENT`/`TOOL`), the places a human could fetch a value from, and the
verification states were the vocabulary of `Requirement` and `Verified` -- two dataclasses that
described a JSON recipe nothing writes any more. The plan's own version lives with the plan, in
`orchestrator.setup_paths.PLAN_SCHEMA_VERSION`.
"""

from __future__ import annotations

#: 2 (2026-09-20): several verdicts changed. A version flag no longer short-circuits to RUN
#: unless it is the whole command (`curl -v <remote>` was RUN, is now ASK), and the scope check
#: now reads a path glued into `--flag=/path`. Anything recorded under 1 was classified by
#: different rules, so it cannot be assumed to still agree with this one.
#: 3 (2026-09-28): verdicts split by plane. A disposable cage runs everything but privilege and
#: arguments naming its own network; a laptop stops asking about punctuation no shell reads,
#: unfrozen pnpm/yarn installs and non-destructive clients of a database on this machine.
#: 4 (2026-09-29, R439): `git remote`/`-v`/`get-url` and `ls-tree`/`cat-file`/`describe`/`blame`
#: read, so they run; `git branch` with a name or -d/-D asks; a database client reached through
#: an `env` prefix, a libpq `host=`/`service=`, 0.0.0.0 or host.docker.internal asks.
#: 5 (2026-09-29, R439 round 3): data resets (`manage.py flush`, `prisma migrate reset`, a
#: package script or Make target that runs one), `find -delete`, shred/truncate/dd, and a
#: recursive chmod/chown or mv of a data folder ask.
#: 6 (2026-10-04): an inline-code flag inside a short-flag cluster (`bash -lc`, `perl -ne`)
#: asks like the bare flag; a container tool named by a path outside the machine's own folders
#: (`./docker`), or aimed elsewhere by `env DOCKER_HOST=` / `COMPOSE_PROJECT_NAME=`, asks.
#: 7 (2026-10-05): inline code under more names asks -- `osascript -e`, `lua`/`Rscript`/`julia`/
#: `swift`/`elixir`/`expect`/`bun`/`tsx`, a versioned interpreter (`python3.12 -c`), `eval`,
#: `make --eval`, and an awk program that reaches a shell (`system(`, a pipe, `getline`);
#: `busybox`/`toybox` are wrappers; `touch -t/-d/-r` asks; `<path> --version` is judged as the
#: file `<path>` is, and only a tool on PATH or in the machine's own folders is a version probe.
#: 8 (2026-10-25): a process signal on a laptop -- `kill`, `pkill`, `killall`, `fuser -k` --
#: asks, in Auto too: varic cannot tell the process is this run's. A throwaway cage still runs it.
CLASSIFIER_VERSION = 8

# Step kinds.
SHELL = 'shell'
SERVICE = 'service'
CHECK = 'check'
STEP_KINDS = (SHELL, SERVICE, CHECK)

# Predicate kinds.
EXIT_ZERO = 'exit_zero'
HTTP_OK = 'http_ok'
PORT_LISTENING = 'port_listening'
# 'this port is free' is not the negation of 'something is listening' in practice -- a setup
# needs to assert a port is AVAILABLE before it binds it, and inverting a predicate is exactly
# the kind of cleverness that makes a plan unreadable.
PORT_FREE = 'port_free'
FILE_EXISTS = 'file_exists'
CMD_EXIT_ZERO = 'cmd_exit_zero'
#: Sign in with the run's test login and fetch a page past it (R439 §7): an app whose first
#: screen is a login is not proven by reaching the login screen.
LOGIN_OK = 'login_ok'
PREDICATE_KINDS = (
    EXIT_ZERO,
    HTTP_OK,
    PORT_LISTENING,
    PORT_FREE,
    FILE_EXISTS,
    CMD_EXIT_ZERO,
    LOGIN_OK,
)

# What the classifier decides. Default is ASK; RUN is an enumerated exception; STOP is absolute.
RUN = 'run'
ASK = 'ask'
STOP = 'stop'

# What a step did.
OK = 'ok'
FAILED = 'failed'
SKIPPED = 'skipped'
STOPPED = 'stopped'
NOT_RUN = 'not_run'
