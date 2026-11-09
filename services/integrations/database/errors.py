"""The one error class the package raises for a refusal it authored."""


class DatabaseError(RuntimeError):
    """A refusal or failure talking to the database, carrying a sentence a person can
    act on. Driver exceptions are NOT wrapped in this — the executor turns both into the
    plane's node failure."""
