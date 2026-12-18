"""What the setup agent is told when its commands land in a throwaway VM (`vm.VmMachine`).

`SYSTEM_BOX` is the setup instructions for that machine: the shared ones (`agent_prompt`) with
the parts about what may be done to the MACHINE written for a box nobody keeps, so the agent
never reads a laptop rule (never install a runtime, `sudo` refused) it must then ignore.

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
else. Exit 137 with `OOMKilled` is memory: Varic tells you so with the words to stop on. \
Never stop services the app needs to make the check pass.

The VM is Varic's own machinery, never the person's concern: in anything they read (chat, \
questions, `blocked_by`) call it "this worker", and never say VM, box, container, Sysbox, \
template or snapshot. Never offer to rerun setup elsewhere, enlarge or resize anything, or \
resume: Varic sizes the VM from the worker. When the project needs more memory than it has, \
say how much it needs and the size of worker that gives it, nothing else.

`read_file`, `list_files` and `grep_code` take paths relative to the project folder. \
Your end check is a `login_ok` when the app has a login (make the test login with the \
project's own command, through `docker compose run -T --rm`), else an `http_ok`."""


def memory_fact(memory) -> str:
    """The VM's memory, a fact the agent plans with: what it has and the most this worker gives."""
    if not memory:
        return ''
    limit, most = memory[0], memory[1]
    more = (
        'all this worker can give'
        if limit >= most
        else f'this worker can give up to {most} GB when nothing else runs on it'
    )
    return (
        f'\n\nMemory: this setup has {limit} GB ({more}). Everything you start shares it: '
        'start what the end check needs, one build at a time.'
    )


#: The machine parts of the instructions, for a box made for this setup and thrown away.
_BOX = {
    'runtimes': """   package.json, not a survey. This machine is a worker made for this setup and deleted or
   copied afterwards: you install whatever the app needs to run -- language runtimes, system
   packages, tools -- with `sudo apt-get install -y`, the runtime's own installer, or its
   official Docker image. Use the version the repository declares -- for example `.nvmrc`,
   `engines`, `.python-version`, `.ruby-version`, `go.mod`, `rust-toolchain`, `.java-version`,
   `.tool-versions`, `runtime.txt`, its Dockerfile. A missing language or tool, whatever the
   stack, is never a reason to stop or ask. Never patch a tool to get past its error, and never write a stand-in file (a stub
   module, a substitute settings file) to get past a missing one.
""",
    'may_not': """- Anything beyond this worker. Inside it nothing needs a yes: installing, `sudo`, and
  stopping or removing the containers, volumes and databases you made here are yours to do.
- Rewriting the repository itself: no `git reset --hard`, no `git checkout` over its files.
""",
    'give_up': """Before you give up, read "How production runs this" and "Branch" below: production's
Dockerfile, CI and Aptfile say which runtime, system packages and architecture the project
really needs. A missing `libsndfile` or `pg_config` is yours to install here; an amd64-only
download on this arm64 worker is a cause to name. If you still must stop, give it as a report,
beside `blocked_by`:
""",
    'shell': """This box is yours and thrown away afterwards, so use the shell
   the way you would on your own machine: chain with `&&`, pipe, use `bash -c`, `python -c` or
   `node -e` -- they all run. A long install or build gets a `timeout` (`timeout 900 npm ci`).
   A step that sits silent with no CPU for minutes is stuck, not slow: stop it and take another
   route -- the runtime's official Docker image, a different base image or architecture, the
   system libraries it builds against, or the way production's Dockerfile installs it --
   instead of waiting it out or retrying the same thing. """,
    'probe': """   Check your own server with `curl -s http://localhost:PORT/...` (add `-I` for headers,
   `-o /dev/null -w '%{http_code}'` for the status), any way you like. Once the app answers and
   you know your end check,
   """,
    'blocked_runtime': """varic stopped you, they said no, or it needs a file, credential or answer only they have
(never a runtime or package: you install those here) -- never for a step you could
""",
}


def _box(attended: dict) -> dict:
    """The shared values with every machine part swapped; a laptop line left in is an error."""
    out = {**attended, **_BOX}
    swaps = (
        ('fix', '   Docker not running is `open -a Docker`, then wait for `docker info`.',
         '   Docker not answering: wait for `docker info`, and read why it failed.'),
        ('questions', 'installs a runtime, or runs something', 'or runs something'),
    )  # fmt: skip
    for key, old, new in swaps:
        if old not in out[key]:
            raise ValueError(f'the laptop line moved: {old!r}')
        out[key] = out[key].replace(old, new)
    return out


def system_box() -> str:
    from setup_engine import agent_prompt

    return agent_prompt._BASE.format(**_box(agent_prompt._ATTENDED))
