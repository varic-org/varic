from django.apps import AppConfig


class DevtoolsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'devtools'

    def ready(self):
        # Celery's `autodiscover_tasks()` imports `<app>.tasks` and NOTHING else, so a
        # @shared_task defined in a sibling module is registered in the web process (which
        # reaches it through api.py) and unregistered in the WORKER — where the enqueue
        # then dies as "Received unregistered task", asynchronously, with the request long
        # since returned 202. App-ready import registers it in every process that loads
        # Django, which is both of them. Not put in `tasks.py` because that file is at its
        # ratcheted size ceiling and may only shrink.
        # The browser runtimes the chat surface renders a PDF with (Phase 4C). Registered
        # HERE because `llm_core.browser` may not import Django, and app-ready is the one
        # hook every process that loads Django passes through. A chat turn renders inside
        # the WEB worker's streaming response (`api/chat*.py` build the `Outputs`), where
        # there is no podman — so the cage is unavailable there and the render sidecar is
        # the browser that answers. The cage is registered first and stays first where a
        # rootless podman exists.
        from django.conf import settings

        from . import browser_renderer
        from .cage import browser as cage_browser
        from .extension import tasks as extension_tasks  # noqa: F401

        # Not where the box is this computer (the desktop profile): the cage image is not
        # on a person's machine, and a `podman` they happen to have would be asked to pull
        # it by name. There the app's own Chromium answers, in-process (`llm_core.browser`
        # registers it on import; the app passes `PLAYWRIGHT_BROWSERS_PATH`).
        if settings.BOX_RPC_TRANSPORT != 'inproc':
            cage_browser.register()
        browser_renderer.register()
