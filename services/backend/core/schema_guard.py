"""What stands between an installed app's SQLite file and the migrations of the app that
has just been started on it. Desktop profile only; `manage.py desktop_migrate` is the caller.

Two things can go wrong when the app on a machine changes and its data does not:

DOWNGRADE. An older app is started on data a newer one has migrated. Django does not
notice: an applied migration it has no file for is ignored, `migrate` says there is nothing
to do, and the old code then reads and writes a schema it does not know. `ahead_of_code`
finds that, reading the file through a read-only connection, and the start is refused.

"Newer" is judged PER APP, BY NUMBER: an applied migration this code has no file for, whose
number is above every migration this code has for that app. Not simply "unknown", because
unknown also means old: a migration file that was since deleted or renumbered
(`devtools.0075_pr_fix_harness` was), or a whole app that was removed. Those are the marks
of an UPGRADE, and refusing them would lock a person out of their own data for updating.

UPGRADE. A migration that fails half-way, or succeeds and is wrong, leaves no way back.
`backup` copies the database beside itself before any pending migration is applied to a
database that already has a schema, and keeps the newest `KEEP`.
"""

import os
import re
import sqlite3
import time
from pathlib import Path

KEEP = 3
BACKUP_MARK = '.backup-'
_NUMBER = re.compile(r'(\d+)_')

DOWNGRADE = (
    'Varic cannot start because its data was last used by a newer version of the app; '
    'install the newest Varic to open it (nothing was changed).'
)
NO_BACKUP = (
    'Varic cannot start because it could not make a safety copy of its data before '
    'updating it ({reason}); nothing was changed.'
)


class Refused(Exception):
    """The start must not go on. `str()` is the one sentence the person is shown."""


def _number(name):
    found = _NUMBER.match(name)
    return int(found.group(1)) if found else None


def applied(db_path):
    """{(app, name)} from the file's `django_migrations`, or an empty set when the file has
    none (a new install). The database file is not written, and no file is made beside it:
    with nothing waiting in a `-wal` file the database is read as it lies (`immutable`, which
    makes no `-shm`); with one, through an ordinary read-only connection, which reads it."""
    wal = f'{db_path}-wal'
    how = 'mode=ro' if os.path.exists(wal) and os.path.getsize(wal) else 'immutable=1'
    conn = sqlite3.connect(f'{Path(db_path).as_uri()}?{how}', uri=True)
    try:
        return set(conn.execute('SELECT app, name FROM django_migrations'))
    except sqlite3.OperationalError as exc:
        if 'no such table' in str(exc):
            return set()
        raise
    finally:
        conn.close()


def ahead_of_code(db_path, known):
    """The applied migrations that a NEWER app wrote, sorted. `known` is {(app, name)} for
    every migration file this code has."""
    highest = {}
    for app, name in known:
        highest[app] = max(highest.get(app, 0), _number(name) or 0)
    return sorted(
        (app, name)
        for app, name in applied(db_path) - set(known)
        if app in highest and (_number(name) or 0) > highest[app]
    )


def backups(db_path):
    """This database's backups, oldest first (the name carries the UTC time)."""
    folder, base = os.path.split(str(db_path))
    prefix = base + BACKUP_MARK
    return sorted(
        os.path.join(folder, name)
        for name in os.listdir(folder)
        if name.startswith(prefix) and not name.endswith('.tmp')
    )


def backup(db_path, now=None):
    """Copy the database to `<name>.backup-<UTC time>` beside it and drop all but the newest
    `KEEP`. SQLite's own online backup, so what is still in the `-wal` file is in the copy
    and the copy is one whole file. Written under a `.tmp` name first: a copy that was cut
    short is never counted as a backup."""
    stamp = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(now))
    target = f'{db_path}{BACKUP_MARK}{stamp}'
    partial = target + '.tmp'
    try:
        source = sqlite3.connect(str(db_path))
        try:
            copy = sqlite3.connect(partial)
            try:
                source.backup(copy)
            finally:
                copy.close()
        finally:
            source.close()
        os.replace(partial, target)
    except (OSError, sqlite3.Error) as exc:
        if os.path.exists(partial):
            os.remove(partial)
        raise Refused(NO_BACKUP.format(reason=exc)) from exc
    for old in backups(db_path)[:-KEEP]:
        os.remove(old)
    return target


def before_migrate(db_path, known, pending):
    """Run before `migrate`. Raises `Refused` on a downgrade; otherwise returns the backup
    it made, or None when none was due (a new install, or nothing to apply). `pending` is
    called only once the downgrade check has passed: it may open the database for writing."""
    if not os.path.exists(db_path) or not applied(db_path):
        return None
    if ahead_of_code(db_path, known):
        raise Refused(DOWNGRADE)
    return backup(db_path) if pending() else None
