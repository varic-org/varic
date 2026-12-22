"""Create a workstream in a test that is not about its chat: no box, no builder agent."""

from unittest import mock

from .. import workstream_chat


def without_chat(test) -> None:
    """Until `test` ends, creating a workstream neither needs nor starts its chat."""
    for name, value in (('refusal', lambda project: ''), ('start', lambda stream, user: None)):
        patcher = mock.patch.object(workstream_chat, name, value)
        patcher.start()
        test.addCleanup(patcher.stop)
