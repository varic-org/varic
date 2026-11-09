"""Transaction-scoped advisory locks, for the database that has them."""

from django.db import NotSupportedError, connection


def xact_lock(*key: int) -> None:
    """Hold advisory lock `key` (one int, or a two-int namespace) until the transaction ends.

    Postgres takes the lock. On SQLite there is nothing to take: `config.settings_desktop`
    opens every transaction BEGIN IMMEDIATE (`core/apps.py` refuses to boot otherwise), so
    the enclosing `atomic()` already excludes every other writer. Any other database has
    neither, and returning quietly there would hand the same job to two callers.
    """
    if connection.vendor == 'sqlite':
        return
    if connection.vendor != 'postgresql':
        raise NotSupportedError(f'xact_lock has no implementation for {connection.vendor!r}.')
    with connection.cursor() as cursor:
        cursor.execute(f'SELECT pg_advisory_xact_lock({", ".join(["%s"] * len(key))})', list(key))
