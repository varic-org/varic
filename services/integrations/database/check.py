"""Save and check, and Check now, for a database row: one `SELECT 1` on the path every use takes."""

from .errors import DatabaseError
from .live import LiveDatabaseBackend

TIMEOUT_S = 10


def check(public_config, secret_config, *, private_ok) -> str:
    """'' when the database answered, else the sentence that says why it did not."""
    backend = LiveDatabaseBackend(public_config, secret_config, private_ok=private_ok)
    try:
        backend.fetch('SELECT 1 AS ok', read_only=True, limit=1, timeout_s=TIMEOUT_S)
    except DatabaseError as exc:
        return str(exc)
    return ''
