"""The loop, and the three things you can type at it: `run`, `probe`, `version`.

`run --local` is the same loop as a child of the desktop app, on the person's own machine:
setup only, no container, and it ends with the app (`local.py`).

One loop, one process, one systemd unit. It polls, it claims, it runs, it reports. There is
no inbound port and there is nothing to configure beyond `/etc/varic-host/host.env`.

**A refusal is LOGGED, always.** A disabled box, a revoked token, an unserved work kind, a
box below its disk floor -- each one says so in this box's journal, in a sentence naming what
to do about it. A box that polls into silence is the bug this whole epic was opened for, and
the box's own log is the first place anyone looks.

**The cadence is the control plane's.** H1 hands back `poll_interval_s` and
`observed_interval_s`, so a fleet's polling rate is changed centrally rather than by
reinstalling every agent.
"""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import threading
import time

from credentials_core import private_reach
from setup_core import netguard
from setup_engine import container

from . import (
    VERSION,
    agent_unit,
    check_unit,
    config,
    local,
    otel,
    probe,
    ref_clone,
    runner_child,
    scan_unit,
    setup_unit,
    work,
)
from .channel import Channel
from .client import Client, Refused

log = logging.getLogger('varic.host_agent')

POLL_S = 5
OBSERVED_S = 60
PROBE_S = 24 * 60 * 60


class Agent:
    def __init__(self, cfg, client=None, runtime=None, channel=None, launcher=None, local=False):
        self.cfg = cfg
        self.local = local
        self.client = client or Client(cfg)
        self.runtime = runtime
        self.channel = channel
        self.supervisor = runner_child.Supervisor(
            cfg, self.client, launcher or (None if local else runner_child.launcher_for(cfg))
        )
        self._setups: dict = {}
        self._agents: set = set()
        self._scans: set = set()
        self.stopping = False
        self.wake = threading.Event()
        self.settings = {'enabled': True, 'work_kinds': list(cfg.kinds), 'max_concurrent': 1}
        self._poll_s = POLL_S
        self._observed_s = OBSERVED_S

    def report(self, isolation=None) -> dict:
        payload = {
            'agent_version': VERSION,
            'container_runtime': self.runtime.bin if self.runtime else '',
            'runtime_version': self.runtime.version if self.runtime else '',
            'disk_free_gb': config.free_gb(self.cfg.workspace_root),
            'workspace_root': self.cfg.workspace_root,
            'last_error': '',
            'runner_version': config.runner_version(),
            'host_protocol': 2,
            'public_ip': self.cfg.public_ip,
            'allow_digest': self.cfg.reach.digest,
        }
        if isolation is not None:
            payload['isolation'] = isolation
        answer = self.client.with_retry(
            lambda: self.client.observed(payload), what='reporting what this worker measured'
        )
        if answer:
            self.settings = answer
            self._poll_s = int(answer.get('poll_interval_s') or POLL_S)
            self._observed_s = int(answer.get('observed_interval_s') or OBSERVED_S)
        return self.settings

    def kinds(self) -> list:
        allowed = set(self.settings.get('work_kinds') or [])
        return [k for k in self.cfg.kinds if k in allowed]

    def in_flight(self) -> int:
        self._setups = {t: w for t, w in self._setups.items() if t.is_alive()}
        working = [w for w in self._setups.values() if not setup_unit.resting(w)]
        return len(working) + self.supervisor.busy

    def tick(self) -> bool:
        if not self.settings.get('enabled', True):
            if self.supervisor.busy:
                self.supervisor.stop_all()
            log.info(
                'This worker is switched off in varic (Settings -> Workers), so it is not '
                'claiming work. Nothing is wrong with the worker.'
            )
            return False
        wanted = self.kinds()
        if not wanted:
            log.info(
                'varic does not let this worker serve %s, so there is nothing to claim. '
                'Change what it accepts in Settings -> Workers.',
                ', '.join(self.cfg.kinds),
            )
            return False
        free = config.free_gb(self.cfg.workspace_root)
        if free < self.cfg.min_free_gb:
            log.error(
                'Only %sG free under %s, below the %sG floor, so this worker is refusing work '
                'rather than dying halfway through an install.',
                free,
                self.cfg.workspace_root,
                self.cfg.min_free_gb,
            )
            return False

        asked = wanted if self.local else [*wanted, *ref_clone.KINDS]
        if any(k in agent_unit.KINDS for k in wanted):
            asked = [*asked, *check_unit.KINDS]
        if self.in_flight() >= int(self.settings.get('max_concurrent') or 1):
            free_of_slots = (*agent_unit.KINDS, *check_unit.KINDS, *scan_unit.KINDS)
            asked = [k for k in asked if k in free_of_slots]
        self._scans = {t for t in self._scans if t.is_alive()}
        if self._scans:
            asked = [k for k in asked if k not in scan_unit.KINDS]
        self._agents = {t for t in self._agents if t.is_alive()}
        if len(self._agents) >= agent_unit.SLOTS:
            asked = [k for k in asked if k not in agent_unit.KINDS]
        if not asked:
            return False
        claimed = self.client.next_work(asked)
        if not claimed:
            return False
        log.info(
            'claimed %s #%s for project %s (%s)',
            claimed['kind'],
            claimed['work_id'],
            claimed['project_id'],
            claimed.get('github_repo') or '?',
        )
        if claimed['kind'] in runner_child.PROCESS_KINDS:
            self.supervisor.spawn(claimed)
            return True
        if claimed['kind'] in check_unit.KINDS:
            threading.Thread(target=self._run_check, args=(claimed,), daemon=True).start()
            return True
        thread = threading.Thread(
            target=self._run_setup, args=(claimed,), name=f'setup-{claimed["work_id"]}'
        )
        if claimed['kind'] in agent_unit.KINDS:
            self._agents.add(thread)
        elif claimed['kind'] in scan_unit.KINDS:
            self._scans.add(thread)
        else:
            self._setups[thread] = claimed['work_id']
        thread.start()
        return True

    def _run_setup(self, claimed: dict) -> None:
        try:
            if claimed['kind'] in agent_unit.KINDS:
                agent_unit.run(self.cfg, self.client, claimed, self.runtime, local=self.local)
            elif claimed['kind'] in scan_unit.KINDS:
                scan_unit.run(self.cfg, self.client, claimed, self.runtime, local=self.local)
            elif self.local:
                work.run_unit(self.cfg, self.client, claimed, runtime=None, local=True)
            elif claimed['kind'] in ref_clone.KINDS:
                ref_clone.run(self.cfg, self.client, claimed, self.supervisor.launcher)
            else:
                work.run_unit(
                    self.cfg,
                    self.client,
                    claimed,
                    runtime=self.runtime,
                    user=probe.agent_user(self.runtime),
                )
        except Refused as exc:
            log.warning('work %s was refused: %s', claimed['work_id'], exc.detail)
        except Exception:
            log.exception('work %s ended badly', claimed['work_id'])

    def _run_check(self, claimed: dict) -> None:
        try:
            check_unit.run(self.cfg, self.client, claimed)
        except Exception:
            log.exception('check %s ended badly', claimed['work_id'])

    def _refused(self, exc: Refused) -> None:
        if exc.status in (401, 403):
            self.supervisor.stop_all()

    def run(self) -> int:
        self.runtime = self.runtime or container.detect()
        if self.runtime is None:
            log.error(
                'No container runtime on this worker. Every project build runs in a container, '
                'always -- install docker or podman and start this again.'
            )
            return 2
        measured = probe.run(self.cfg, self.runtime)
        try:
            self.report(isolation=measured)
        except Refused:
            pass

        if not measured.get('ok'):
            log.error('This worker cannot start a container: %s', measured.get('why') or '?')
            return 3
        if not measured.get('egress_guard'):
            log.warning(
                'Setup cages on this worker have no egress guard, so a setup could reach this '
                "machine's network (on a cloud VM, its metadata service). Setup still runs and "
                'asks before network commands. On docker, re-run the installer to add the guard.'
            )
        if not measured.get('cgroup_enforced'):
            log.warning(
                'Per-container memory and CPU limits are NOT enforced by this kernel and '
                'runtime. The systemd unit is what protects the worker; do not remove its '
                'MemoryMax/CPUQuota/TasksMax.'
            )
        self.supervisor.adopt()
        log.info('sweeping %s leftovers from a previous run', work.sweep(self.cfg, self.runtime))
        setup_unit.gc_store(self.cfg, 'cage')
        self.channel = self.channel or Channel(self.cfg, self.client)
        self.channel.start()

        next_observed = time.monotonic() + self._observed_s
        next_probe = time.monotonic() + PROBE_S
        fresh = None
        while not self.stopping:
            now = time.monotonic()
            if now >= next_probe:
                fresh = probe.run(self.cfg, self.runtime)
                next_probe = now + PROBE_S
                next_observed = now
            if now >= next_observed:
                try:
                    self.report(isolation=fresh)
                except Refused as exc:
                    self._refused(exc)
                fresh = None
                next_observed = time.monotonic() + self._observed_s
            try:
                self.supervisor.poll()
                busy = self.tick()
            except Refused as exc:
                self._refused(exc)
                busy = False
            except Exception:
                log.exception('poll failed')
                busy = False
            if not busy:
                time.sleep(min(self._poll_s, runner_child.BEAT_S))
        self.channel.stop()
        return 0

    def run_local(self) -> int:
        local.prune(self.cfg)
        setup_unit.gc_store(self.cfg, 'native')
        next_observed = 0.0
        while not self.stopping:
            try:
                if time.monotonic() >= next_observed:
                    self.report()
                    next_observed = time.monotonic() + self._observed_s
                busy = self.tick()
            except Refused as exc:
                if exc.status in (401, 403):
                    return 4
                busy = False
            except Exception:
                log.exception('poll failed')
                busy = False
            if not busy:
                self.wake.wait(self._poll_s)
        return 0


def cli(argv=None) -> int:
    parser = argparse.ArgumentParser(prog='varic-host', description=__doc__)
    parser.add_argument('command', nargs='?', default='run', choices=('run', 'probe', 'version'))
    parser.add_argument('--verbose', action='store_true')
    parser.add_argument(
        '--local',
        action='store_true',
        help="run as a child of the desktop app: setup only, in the person's own folder",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format='%(asctime)s %(levelname)s %(message)s',
    )
    if args.command == 'version':
        print(VERSION)
        return 0

    try:
        cfg = config.from_env()
    except config.Misconfigured as exc:
        log.error('%s', exc)
        return 2

    if args.command == 'probe':
        found = probe.run(cfg)
        for key in sorted(found):
            print(f'{key}: {found[key]}')
        return 0 if found.get('ok') else 1

    private_reach.install(cfg.reach)
    netguard.allow_private(lambda ip: cfg.reach.refused(ip) is None)
    otel.seal()
    if args.local and args.command == 'run':
        return local.main(cfg, Agent)

    agent = Agent(cfg)

    def stop(_signum, _frame):
        log.info('stopping after the current setup; runner children keep going')
        agent.stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    return agent.run()


if __name__ == '__main__':
    sys.exit(cli())
