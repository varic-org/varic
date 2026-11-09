from django.apps import AppConfig


class AgentbuilderConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'agentbuilder'

    def ready(self):
        from . import integrations  # noqa: F401  (self-registers every connector into the REGISTRY)
