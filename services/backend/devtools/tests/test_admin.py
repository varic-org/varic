"""The admin renders for every model, and covers every model.

`manage.py check` validates admin declarations statically, but it does not execute a
query. A `search_fields` or `list_filter` naming a field the ORM cannot filter on
passes checks and then 500s the first time someone uses the page — so these tests
fetch the real changelist and add form for every registered model.

`test_every_model_is_registered` is the gate that keeps this from drifting again: the
admin was at 6 of 37 models, with `agentbuilder` unregistered entirely, because
nothing failed when a new model arrived without one.
"""

from django.apps import apps
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

# Third-party and Django's own apps bring their own admin decisions; this is about ours.
OUR_APPS = ('core', 'devtools', 'opsconsole', 'agentbuilder')


def _our_models():
    out = []
    for label in OUR_APPS:
        out.extend(apps.get_app_config(label).get_models())
    return out


class AdminCoverageTests(TestCase):
    def test_every_model_is_registered(self):
        """A new model must arrive with an admin — auto_register makes that automatic."""
        missing = [
            f'{m._meta.app_label}.{m.__name__}'
            for m in _our_models()
            if m not in admin.site._registry
        ]
        self.assertEqual(
            missing,
            [],
            f'Models with no admin: {missing}. Add an @admin.register class, or check '
            f"that the app's admin.py calls auto_register().",
        )


class AdminPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_superuser(
            username='admin@example.com', email='admin@example.com', password='x'
        )

    def setUp(self):
        self.client = Client()
        self.client.force_login(self.user)

    def _pages(self):
        for model in _our_models():
            if model not in admin.site._registry:
                continue
            info = (model._meta.app_label, model._meta.model_name)
            yield model, reverse('admin:%s_%s_changelist' % info), 'changelist'
            yield model, reverse('admin:%s_%s_add' % info), 'add'

    def test_pages_render(self):
        for model, url, kind in self._pages():
            with self.subTest(model=model.__name__, page=kind):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_changelist_search_runs(self):
        """search_fields must be usable, not merely declared.

        Searching is what turns a bad field name into a runtime FieldError, and it is
        the whole reason a generated admin needs a real test rather than checks alone.
        """
        for model in _our_models():
            options = admin.site._registry.get(model)
            if not options or not options.search_fields:
                continue
            info = (model._meta.app_label, model._meta.model_name)
            url = reverse('admin:%s_%s_changelist' % info)
            with self.subTest(model=model.__name__):
                self.assertEqual(self.client.get(url, {'q': 'varic'}).status_code, 200)
