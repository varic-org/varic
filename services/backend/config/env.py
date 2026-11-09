"""Where settings read their values from.

Hosted reads the process environment and then a `.env` file, which python-decouple finds
by walking UP from the calling module's directory. That walk is why this module must stay
in `config/`, beside the settings that call it: the search starts where it always did.

The desktop profile must not walk. Wherever the app is launched from, some ancestor's
`.env` is not this process's configuration, so it calls `use_process_env_only()` first.
"""

from decouple import Config, RepositoryEmpty
from decouple import config as _auto

_source = _auto


def config(*args, **kwargs):
    return _source(*args, **kwargs)


def use_process_env_only() -> None:
    global _source
    _source = Config(RepositoryEmpty())
