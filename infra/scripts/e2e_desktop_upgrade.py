#!/usr/bin/env python3
"""The backend's DESKTOP profile when the app on a machine changes and its data does not.

The upgrade path is the one no test walks: every other gate migrates an EMPTY file from
zero. This starts the backend the way the app does -- `manage.py desktop_migrate`, then
`gunicorn -c config/gunicorn_desktop.py` -- on data that an older app, and then a newer
one, left behind:

    a new install   -> migrated from zero; no backup (there was nothing to keep)
    an OLDER schema -> the same data with several apps migrated BACKWARDS (what an older
                       app's database looks like): it is copied first, then migrated; the
                       server boots and still has the project; the copy is the older schema
                       with the project in it
    again and again -> the newest three copies are kept
    nothing pending -> no copy
    a NEWER schema  -> one applied migration this code has no file for: refused with one
                       sentence, exit 3, the database byte-identical, no copy made

Everything lives in one temp dir, HOME included; nothing is read from any `.env` and the
caller's environment is not passed on. No model, no network.

Usage:
    python infra/scripts/e2e_desktop_upgrade.py
Python: BACKEND_PY, else ./.venv, else this interpreter (see e2e_desktop_backend.py).
"""

import hashlib
import os
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import e2e_desktop_backend as desk  # noqa: E402 -- the session client and python lookup
import e2e_kit as base  # noqa: E402 -- check / free_port

BACKEND = desk.BACKEND
NEWER = (
    'Varic cannot start because its data was last used by a newer version of the app; '
    'install the newest Varic to open it (nothing was changed).'
)
#: Migrated backwards by this many of their own migrations to make "an older app's data".
OLDER_BY = {'devtools': 3, 'agentbuilder': 2, 'core': 1}


def main():
    py = desk.backend_python()
    if py is None:
        print('✗ no python with django + gunicorn + cryptography + requests.')
        print('  run: pip install -r services/backend/requirements.txt   (or set BACKEND_PY=...)')
        return 1

    tmp = os.path.realpath(tempfile.mkdtemp(prefix='varic-e2e-upgrade-'))
    home, data, scratch, repo = (os.path.join(tmp, n) for n in ('home', 'data', 'tmp', 'repo'))
    for path in (home, data, scratch, repo):
        os.makedirs(path)
    subprocess.run(['git', 'init', '-q', '-b', 'main', repo], check=True)
    db_path = os.path.join(data, 'varic.sqlite3')
    port = base.free_port()
    env = {
        'PATH': os.pathsep.join([os.path.dirname(py), '/usr/bin', '/bin']),
        'HOME': home,
        'TMPDIR': scratch,
        'LANG': 'en_US.UTF-8',
        'PYTHONDONTWRITEBYTECODE': '1',
        'PYTHONUNBUFFERED': '1',
        'DJANGO_SETTINGS_MODULE': 'config.settings_desktop',
        'VARIC_DATA_DIR': data,
        'VARIC_PORT': str(port),
        'VARIC_INSTALL_SECRET': secrets.token_hex(32),
        'VARIC_HOST_TOKEN': secrets.token_hex(32),
    }
    log_path = os.path.join(tmp, 'server.log')
    children = []

    def manage(*args):
        return subprocess.run(
            [py, 'manage.py', *args], cwd=BACKEND, env=env, capture_output=True, text=True
        )

    def rows(sql, *params, path=db_path):
        db = sqlite3.connect(path, timeout=10)
        try:
            return db.execute(sql, params).fetchall()
        finally:
            db.close()

    def applied(path=db_path):
        return set(rows('SELECT app, name FROM django_migrations', path=path))

    def backups():
        return sorted(n for n in os.listdir(data) if '.backup-' in n)

    def sha():
        with open(db_path, 'rb') as f:
            return hashlib.sha256(f.read()).hexdigest()

    def boot(api):
        with open(log_path, 'a') as log:
            server = subprocess.Popen(
                [py, '-m', 'gunicorn', '-c', 'config/gunicorn_desktop.py', 'config.wsgi'],
                cwd=BACKEND,
                env=env,
                start_new_session=True,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        children.append(server)
        deadline = time.time() + 40
        while time.time() < deadline and server.poll() is None:
            try:
                if api.call('GET', '/csrf/')[0] == 200:
                    break
            except OSError:
                pass
            time.sleep(0.1)
        return server

    def quit_(server):
        os.killpg(os.getpgid(server.pid), signal.SIGTERM)
        server.wait(timeout=15)

    def make_older():
        """Migrate a few apps backwards; returns what is no longer applied."""
        before = applied()
        for app, steps in OLDER_BY.items():
            names = [
                r[0]
                for r in rows('SELECT name FROM django_migrations WHERE app = ? ORDER BY id', app)
            ]
            # Row order is not graph order: behind a merge migration, the row `steps` back can
            # be one parent while the other stays applied (0199 merging two 0198s undid only
            # two). Step further back until `steps` of this app's migrations really are undone.
            for back_by in range(steps, len(names) + 1):
                target = names[-back_by - 1] if len(names) > back_by else 'zero'
                back = manage('migrate', app, target, '--noinput')
                if back.returncode or sum(a == app for a, _ in before - applied()) >= steps:
                    break
            base.check(
                f'{app}: migrated back {steps} to {target}',
                back.returncode == 0,
                back.stderr[-600:],
            )
        return before - applied()

    try:
        print('== A new install ==')
        head_sha = None
        first = manage('desktop_migrate')
        base.check('desktop_migrate from zero', first.returncode == 0, first.stderr[-600:])
        base.check('nothing to keep, so no backup', backups() == [], f'{backups()}')
        head = applied()
        api = desk.Api(f'http://127.0.0.1:{port}')
        server = boot(api)
        desk.sign_in(api, py, env)
        s, project = api.call(
            'POST',
            '/projects/',
            {'name': 'kept across the upgrade', 'repo_path': repo},
        )
        base.check('POST /projects/ -> 200', s == 200, f'{s} {project}')
        if s != 200:
            return 1
        quit_(server)

        print("\n== An OLDER app's data: the same file, several apps migrated backwards ==")
        undone = make_older()
        base.check(
            f'{len(undone)} migrations are pending again, across more than one app',
            # Per app, not a count: stepping back past a merge migration leaves its sibling
            # branch applied, so fewer than OLDER_BY's steps can come undone.
            {app for app, _ in undone} == set(OLDER_BY),
            f'{sorted(undone)}',
        )
        older = applied()
        up = manage('desktop_migrate')
        base.check('desktop_migrate on the older data', up.returncode == 0, up.stderr[-600:])
        made = backups()
        base.check(
            'it was copied first: one backup beside the database',
            len(made) == 1 and 'backup: ' in up.stdout,
            f'{made}',
        )
        base.check(
            'every migration is applied again', applied() == head, f'{sorted(head - applied())}'
        )
        if made:
            copy = os.path.join(data, made[0])
            base.check(
                'the backup is the OLDER schema, whole, with the project in it',
                applied(path=copy) == older
                and rows('PRAGMA integrity_check', path=copy) == [('ok',)]
                and rows('SELECT name FROM devtools_project', path=copy)
                == [('kept across the upgrade',)],
                f'{sorted(applied(path=copy) ^ older)}',
            )
            base.check(
                "the backup is this user's alone",
                os.stat(copy).st_mode & 0o077 == 0,
                oct(os.stat(copy).st_mode),
            )
        server = boot(api)
        desk.sign_in(api, py, env)
        s, listed = api.call('GET', '/projects/')
        base.check(
            'the server boots on the migrated data and still has the project',
            s == 200 and [p['name'] for p in listed] == ['kept across the upgrade'],
            f'{s} {str(listed)[:300]}',
        )
        quit_(server)

        print('\n== Upgraded again and again: the newest three copies are kept ==')
        for _ in range(3):
            time.sleep(1.1)  # a backup is named to the second
            make_older()
            again = manage('desktop_migrate')
            base.check('desktop_migrate', again.returncode == 0, again.stderr[-600:])
        kept = backups()
        base.check(
            'four upgrades, three backups, the first one gone',
            len(kept) == 3 and made[0] not in kept,
            f'{kept}',
        )
        idle = manage('desktop_migrate')
        base.check(
            'nothing pending: no new backup',
            idle.returncode == 0 and backups() == kept,
            f'{backups()}',
        )

        print("\n== A NEWER app's data: one applied migration this code has no file for ==")
        db = sqlite3.connect(db_path)
        db.execute(
            "INSERT INTO django_migrations (app, name, applied) VALUES ('devtools', '9999_from_a_newer_app', '2030-01-01')"
        )
        db.commit()
        db.close()
        head_sha, listing = sha(), sorted(os.listdir(data))
        refused = manage('desktop_migrate')
        base.check(
            'desktop_migrate exits 3',
            refused.returncode == 3,
            f'{refused.returncode} {refused.stderr[-600:]}',
        )
        base.check(
            'stderr is that one sentence and nothing else',
            refused.stderr.strip() == NEWER,
            refused.stderr[-600:],
        )
        base.check(
            'the database is byte-identical and nothing was added beside it',
            sha() == head_sha and sorted(os.listdir(data)) == listing,
            f'{sorted(os.listdir(data))}',
        )
    finally:
        for child in children:
            if child.poll() is None:
                try:
                    os.killpg(os.getpgid(child.pid), signal.SIGKILL)
                except ProcessLookupError:
                    pass
        if base.FAIL and os.path.exists(log_path):
            with open(log_path) as log:
                print('\n--- server.log (tail) ---\n' + log.read()[-3000:])
        shutil.rmtree(tmp, ignore_errors=True)

    print(f'\n{base.PASS} passed, {base.FAIL} failed')
    return 1 if base.FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
