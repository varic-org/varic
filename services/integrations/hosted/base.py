"""What a server Varic HOSTS is — the definition of the hosted seam.

A hosted server is one Varic RUNS as a child process for a connection the person saved
(MongoDB's own MCP server), rather than one it dials at an address. The person supplies a
secret and a Read only choice; the command, its arguments and its environment come ONLY from
the provider file here (`<id>.py` exposing `HOSTED`), so no row field ever becomes a command.
A row's own `transport: stdio` or `command` is still refused by the resolver.

THE ROLES. `Hosted` is the definition; a provider subclasses it and implements `spawn`;
`Launch` is what the consumer (`llm_core.sources`, through `launch_for`) holds for one child:
`start()` in a worker thread right before the spawn, `close()` when the session ends. `vet` is
an OPTIONAL capability — a provider without one has no `vet` attribute, never a stub.

ONE CHILD PER `sources.build()`, AND A PER-PROCESS CAP. Each child is ~160 MB, so at most
`CAP` run at once in one process; the next is refused with a sentence that lands in the
run's `not_reached`, never a silent wait.
"""

import threading
from dataclasses import dataclass

CAP = 4
BUSY = '{name}: Varic is already running {cap} of these here — try again in a moment'
CLOSED = 'closed before it started'

_slots = threading.BoundedSemaphore(CAP)


class HostedRefused(Exception):
    """The server may not be started: `str()` is the sentence the run reports."""


class HostedNotInstalled(HostedRefused):
    """Its package (or the Node that runs it) is not on this machine yet."""


@dataclass(frozen=True)
class Spec:
    command: str
    args: tuple
    env: dict


class Hosted:
    """One server Varic runs. A provider sets `id`, `name`, `package` (its npm name under
    `node_modules`), `entry` (the file inside it Node runs) and `note` (said on the source's
    description line), and implements `spawn(source, launch) -> Spec`."""

    id = ''
    name = ''
    package = ''
    entry = ''
    note = ''


class Launch:
    """One child's lifetime around the provider's `spawn`. `close()` is idempotent and safe
    from any thread, including while `start()` is still running in another."""

    def __init__(self, hosted, source):
        self.hosted = hosted
        self.source = source
        self.note = hosted.note
        self._closers = []
        self._lock = threading.Lock()
        self._closed = False
        self._slot = False
        if hasattr(hosted, 'vet'):
            self.vet = self._vet

    def _vet(self, args, read_only):
        return self.hosted.vet(args, self.source.get('read_only') is not False, read_only)

    def start(self) -> Spec:
        if not _slots.acquire(blocking=False):
            raise HostedRefused(BUSY.format(name=self.hosted.name, cap=CAP))
        with self._lock:
            self._slot = True
            closed = self._closed
        if closed:
            self.close()
            raise HostedRefused(CLOSED)
        try:
            return self.hosted.spawn(self.source, self)
        except BaseException:
            self.close()
            raise

    def on_close(self, fn):
        """Run `fn` when the child ends — at once, if it already has."""
        with self._lock:
            if not self._closed:
                self._closers.append(fn)
                return
        fn()

    def close(self):
        with self._lock:
            closers, self._closers = self._closers, []
            self._closed = True
            slot, self._slot = self._slot, False
        for fn in reversed(closers):
            fn()
        if slot:
            _slots.release()
