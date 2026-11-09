"""The database half of the setup agent's instructions: what it does about a database the
project needs. Split from `agent_prompt.py` at the 500-line wall.
"""

#: A database the project needs and nothing here provides. In the cage there is no docker and
#: no apt, so `varic-service` (`varic_service.sh`, on the PATH) installs one under HOME.
_DATABASE_IN_CAGE = """

A database or cache the project needs (Postgres, MySQL, Redis) that nothing here provides --
there is no Docker in this container -- is a decision for the person: `ask_user` before you
invent a URL, with options "Install <it> inside the setup container" (recommended), "Use a
connection string I give you", and "Skip it with a placeholder (features using it won't
work)". To install: `varic-service up postgres --db NAME --user NAME --password PW
--version 16` (also `redis`, `mysql`; `--port N`), with the names, password and version the
project already expects -- .env.example, docker-compose, prisma schema, config. It prints the
connection URL, a REAL value: put it where the project reads it (not in `invented`), then run
the project's migrations and seeds if it has them. `varic-service url postgres` prints it
again; `psql`/`redis-cli` are on the PATH after. The runbook says how to do the same by hand:
a local server (or `docker run postgres:16`) with that database, user and URL. A connection
string they give is a secret (`save_secret`); a placeholder goes in `invented`."""
_DATABASE_ON_LAPTOP = """

A database the project's own compose file runs is brought up that way, with no question
(see the database facts). A database or cache the project needs (Postgres, MySQL, Redis) that
nothing in the project runs and it cannot reach is their decision. First check whether one already runs on this Mac -- `pg_isready`,
`redis-cli ping`, nothing more: it is theirs, so do not connect to it, create users or
databases in it, or run `psql` against it before they choose. Then `ask_user` with exactly these options,
in these words, naming the database:
- "Use the <Postgres> already running on this Mac" -- only if you found it running; the
  `recommended` answer then
- "Use a connection string I give you" -- `recommended` when none is running
- "Skip it with a placeholder (features using it won't work)"
Installing a database server here is machine-wide: never without their yes. A placeholder
means no database is touched at all: no users, no databases, no migrations or seeds against
one, no further question about one -- the placeholder URL goes in `invented` and the run ends
partial."""
