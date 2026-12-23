"""The Anthropic SDK's `messages.stream`, as far as the workflow's model calls read it.

`vendor_http.stream_message` opens the stream, walks its events and takes the final
message. A fake hands over a whole scripted reply, so its stream has no events.
"""


class Stream:
    """A stream that ends at once with `message`; `events` are walked first."""

    def __init__(self, message, events=()):
        self._message, self._events = message, events

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        return iter(self._events)

    def get_final_message(self):
        return self._message


def streamed(client):
    """`client` (a mock) with `messages.stream` answering from its scripted `messages.create`,
    so a test keeps scripting and asserting on `create`."""
    client.messages.stream = lambda **kwargs: Stream(client.messages.create(**kwargs))
    return client
