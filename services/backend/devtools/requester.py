"""Who asked for a ticket's work, as the pull request's description names them."""

from . import local_box


def name_of(user) -> str:
    """A person's name with no email address in it: sign-up makes the username the address, so
    only the part before the `@` is used. '' on this computer's one unnamed user."""
    if user is None:
        return ''
    full = user.get_full_name().strip()
    if full and '@' not in full:
        return full
    return '' if local_box.on_this_computer() else user.username.split('@')[0].strip()


def names(tickets) -> str:
    """Everyone who asked for `tickets`, each once, in order: `Sam Rivera, Maya Okafor`."""
    found = (name_of(t.requested_by) for t in tickets)
    return ', '.join(dict.fromkeys(n for n in found if n))
