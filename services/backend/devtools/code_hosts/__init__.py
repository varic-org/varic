"""Code hosts a workspace connects and a project picks its repository from.

A host module provides `INTEGRATION` and `KIND` (the `Connection` it is held on), `LABEL`,
`account(token)`, `repos(token, via)`, `repo_access(token, full_name)` and `web_url(full_name)`.
"""

from . import github
from .errors import HostRefused, HostUnreached

HOSTS = {'github': github}

__all__ = ['HOSTS', 'HostRefused', 'HostUnreached', 'github']
