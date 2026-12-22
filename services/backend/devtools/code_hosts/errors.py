class HostUnreached(Exception):
    """The host could not be asked: nothing was said about the credential."""


class HostRefused(Exception):
    """The host no longer accepts the credential."""
