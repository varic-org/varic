"""A server's Slack listener: the Cloud connection's own Slack apps over Socket Mode.

Runs as its own compose service (`slack-socket`), never inside a web worker: one process
holds every workspace's socket, and the rows say whether it is listening
(`devtools.agents_socket.beat`). `--once` connects, beats and returns (a check, a test).
`--healthy` exits 0 while the running listener's process beat is fresh (the compose
healthcheck): it beats every pass, with or without rows.
"""

from django.core.management.base import BaseCommand

from devtools import agents_socket


class Command(BaseCommand):
    help = "Listen to every workspace's own Slack app over Socket Mode."

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true', help='One pass, then exit.')
        parser.add_argument('--healthy', action='store_true', help='Exit 1 unless listening.')

    def handle(self, *args, **opts):
        if opts['healthy']:
            raise SystemExit(0 if agents_socket.healthy() else 1)
        if opts['once']:
            agents_socket.WORKFLOW = True
            agents_socket.ensure_all()
            agents_socket.beat()
            return
        self.stdout.write('slack-socket: listening')
        agents_socket.listen()
