"""One build, several pages of one origin — and every mark knowing which one it came from.

THE BUG THIS PINS. A designer marks up `/pricing`, walks to `/demo` in the same tab and
marks again. Every mark used to inherit the ENVELOPE's page — where the session began —
so the second page's marks were attributed to the first page's route, silently. The
route is what pins ONE instance of a shared component; the coding agent is told, in the
objective, which page each mark was made on, and the ledger records it per row.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_multipage
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from devtools.models import DevToolsTicket, ExtensionVerdict
from devtools.tests.test_extension_arc import ArcTestCase, entry, packet


class MultiPageTestCase(ArcTestCase):
    def _two_pages(self):
        marks = [entry('e_1', ['t_1']), entry('e_2', ['t_2'])]
        marks[0]['page'] = {'path': '/pricing', 'url': 'https://app.customer.com/pricing'}
        marks[1]['page'] = {'path': '/demo', 'url': 'https://app.customer.com/demo'}
        return self.build_with(packet(marks, ['t_1', 't_2']))


class MarksKeepTheirPagesTests(MultiPageTestCase):
    def test_each_ledger_row_records_its_own_page(self):
        build = self._two_pages()
        rows = {r.entry_id: r for r in ExtensionVerdict.objects.filter(build=build)}
        self.assertEqual(rows['e_1'].route_path, '/pricing')
        self.assertEqual(rows['e_2'].route_path, '/demo')

    def test_the_objective_names_each_marks_own_page(self):
        build = self._two_pages()
        what = DevToolsTicket.objects.get(id=f'EXT-{build.build_id}').what_to_do
        self.assertIn('MARK 1 of 2', what)
        self.assertIn('on /pricing', what)
        self.assertIn('on /demo', what)
        self.assertIn('2 pages of one site', what)

    def test_the_pr_body_lists_every_route(self):
        build = self._two_pages()
        self.assertIn('`/pricing`', build.pr_body)
        self.assertIn('`/demo`', build.pr_body)

    def test_one_build_is_still_one_envelope_whatever_the_page_count(self):
        build = self._two_pages()
        self.assertEqual(DevToolsTicket.objects.filter(project=self.project).count(), 1)
        rows = ExtensionVerdict.objects.filter(build=build)
        self.assertEqual({r.ticket_id for r in rows}, {f'EXT-{build.build_id}'})

    def test_a_mark_the_routes_do_not_mention_gets_no_invented_page(self):
        """Naming the page the session started on would be a confident lie — the exact
        bug that made marks stamp their own page in the first place. The mark still
        rides the build (its own entry page is used), and its row does not claim a
        route the ingest never reported."""
        marks = [entry('e_1', ['t_1'])]
        body = packet(marks, ['t_1'])
        build = self.build_row(body)
        build.routes = []  # a route list an older ingest failed to write
        build.save(update_fields=['routes'])
        from devtools.extension import arc as extension_arc

        extension_arc.run_build(build)
        row = ExtensionVerdict.objects.get(build=build)
        self.assertEqual(row.decision, ExtensionVerdict.Decision.PENDING)
        self.assertEqual(row.route_path, '')
