"""What the setup agent is told when its commands land in a throwaway VM (`vm.VmMachine`).

The VM is the opposite of the cage: Docker, root through `sudo` and the network are all
there, because the VM itself is the wall. So the instruction is the README's own way --
the repository's compose file, its Dockerfiles, its own services -- not a re-creation of
them with whatever happens to be installed.
"""

IN_VM = """

Commands run INSIDE a throwaway Linux VM made for this setup, and varic asks your end-check \
urls from inside that same VM, so `http://localhost:PORT/` is right. The VM has Docker and \
Docker Compose, `sudo` without a password, and the network. Nothing in it is anyone's: it is \
deleted or copied afterwards, so you install and start what the project needs without asking.

Run the project the way its README and its own files do. When the repository ships a \
compose file or Dockerfiles for local development, use them as written: `docker compose \
build`, its own migrate and seed commands through `docker compose run -T --rm <service> ...`, \
then `docker compose up -d`. Bring up every service that compose file defines -- its \
databases, caches, search engines and workers are the real thing here, never a placeholder, \
and none of them goes in `invented`. A command it needs that is missing from the VM \
(`make`, `jq`) is `sudo apt-get install -y <it>`.

Do not edit tracked files to make it start. A setting the project reads from its \
environment goes in the `.env` (or override file) its compose file reads; read the \
settings code to learn the names and give each a working local value (a database URL that \
points at the compose service, a fresh secret key). A value only the owner can give (an \
API key for a paid service) is `ask_user`, then `invented` only after they say skip.

If a container exits or is killed, read `docker compose logs <service>` before anything \
else. Exit 137 with `OOMKilled` is memory: say so in `blocked_by` with how much the VM has \
(`free -g`), never stop services to make the check pass.

`read_file`, `list_files` and `grep_code` take paths relative to the project folder. \
Your end check is a `login_ok` when the app has a login (make the test login with the \
project's own command, through `docker compose run -T --rm`), else an `http_ok`."""
