"""What the extension suites share: a project whose Extension builder can take a build."""

from unittest import addModuleCleanup, mock

from ..extension import agent as extension_agent

MODEL = 'claude-sonnet-5-5'


def setUpModule():
    """A module that imports this accepts builds without an agent behind them."""
    patch = mock.patch.object(extension_agent, 'refusal', return_value='')
    patch.start()
    addModuleCleanup(patch.stop)


def picked(project, user):
    """The project's Extension builder with a model picked, as a person saves it."""
    agent = extension_agent.builder(project, user)
    type(agent).objects.filter(pk=agent.pk).update(provider='anthropic', model=MODEL)
    agent.refresh_from_db()
    return agent
