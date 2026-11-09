"""The desktop profile's server on Windows, where gunicorn cannot run (it needs `fork` and
`fcntl`):
    DJANGO_SETTINGS_MODULE=config.settings_desktop python -m config.serve_windows

The same life as `config/gunicorn_desktop.py`, in one process: one server per data folder
(an `msvcrt` lock on `<VARIC_DATA_DIR>/server.lock`), the secrets out of the environment
before anything starts, then the boot sweep, the transaction watch, the scheduler and the
agents' Slack and webhook listeners, and waitress serving the app on 16 threads.
"""

import logging
import msvcrt
import os
import sys

THREADS = 16


def _lock(data_dir):
    """Refuse to be the second server on this data folder. Held for the process's life; Windows
    drops it when the process is gone, however it went."""
    os.makedirs(data_dir, exist_ok=True)
    handle = open(os.path.join(data_dir, 'server.lock'), 'a+')  # noqa: SIM115 -- held open
    handle.seek(0)
    try:
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        sys.stderr.write(f'Varic is already running on {data_dir}. Quit that one before '
                         'starting another.\n')  # fmt: skip
        sys.exit(1)
    return handle


def main():
    from config import gunicorn_desktop as life

    held = _lock(os.environ['VARIC_DATA_DIR'])  # noqa: F841 -- the lock lives as long as this
    from django.core.wsgi import get_wsgi_application

    app = get_wsgi_application()
    life._forget_secrets()
    from core import boot_sweep, scheduler, txwatch

    txwatch.start()
    try:
        boot_sweep.run()
    except Exception:
        logging.getLogger('varic.boot_sweep').exception('boot sweep failed')
    scheduler.start()
    from devtools import agents_hooks, agents_socket

    agents_socket.start()
    agents_hooks.start()
    from waitress import serve

    serve(app, host='127.0.0.1', port=int(os.environ['VARIC_PORT']), threads=THREADS)


if __name__ == '__main__':
    main()
