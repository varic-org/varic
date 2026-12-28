"""Real-BROWSER gate: Integrations offers only what the engines use — three groups, a door
each, and Browse lists only the presets the engine serves (R382 v3, R384).

The grouped list had two defects in live use: it offered things no run uses, and browsing
connections gave no way to tell which entry was an MCP server and which a plain connection.
So the catalog is cut to the six things a run reads, and each group's door
says what goes through it — `Add MCP server` under Sources, `Add database` under Databases,
the fixed slots under Used by varic. Browse came back the same day as Sources' SECOND door
(mock: `docs/mocks/integrations-browse-preset.html`), listing exactly the presets
`services/integrations/mcp/` serves — one fact-sheet file each — so a card exists only
where a step can already use what it saves.

What this file drives, against the real stack and the built SPA:

  - the three <h2>s in order; `Browse connections` exactly once, under Sources;
  - `Add MCP server` opens a form with an address field, and a save lands a row under
    Sources — read back over the API, never from the DOM;
  - Browse: a list of servers and NOTHING ELSE — the "Connect by address" row the first
    version carried was cut the same day (an address is what the door is for), so the
    search narrows to Sentry on "sen" and to an empty state on "datadog" that
    sends the person back to the door rather than offering a second entrance;
    picking Sentry opens the same form with the name and address filled, ONE token field
    and no headers box; a blank token is refused by sentence; a save lands an `http` row
    carrying `public_config.preset = 'sentry'` beside its url, the page shows it as
    `Sentry · mcp.sentry.dev`, and Browse then says Connected on the card. The header the
    preset composed is proven ON THE WIRE — the request body is captured with Playwright,
    because the secret is never readable back through the API;
  - `Start blank instead` on a preset form is today's blank form: headers box, no token;
  - in a personal workspace — which the harness is — `Add database` opens a form titled
    after the door, saying what a database is, with an Engine dropdown above the fields —
    the design system's, never a native `<select>` — a database can be any of Postgres,
    MySQL and many more — that offers exactly the engines this plane's registry serves
    over the catalog route
    (R385) — Postgres by default, and a save lands a row under Databases as `name ·
    Postgres`, read back over the API; choosing MySQL lands `engine: mysql` and the row reads
    `name · MySQL`. The database executor (`integrations.database`) runs on both planes
    since 2026-09-18 (`workflow_nodes_database.py` locally, `run_builder.py` in the cloud),
    so the door is on both too (R382 v2, R383);
  - the word "MCP" is on the Sources group and on no row's sentence;
  - a row saved for a vendor that was cut still renders, under Databases, reading
    "Not supported — remove it", with Remove as its only action.

Deps and run (needs playwright + chromium + a built apps/frontend/dist):

    python -m unittest \
        infra.scripts.journeys.test_browser_integrations -v
"""

import json
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # siblings, by bare name

import _browser_harness as harness  # noqa: E402
from _integrations_case import (
    CONNECTIONS,
    IntegrationsCase,
    S,
    _delete,
    _rows,
    setUpModule,
)

# Re-exported so `python -m unittest <this module>` runs the fixture that boots the stack.
__all__ = ['IntegrationsTest', 'setUpModule']


def _settings(row):
    """What the form saved, without the stamps its check leaves beside it."""
    stamps = ('validated_at', 'validation_error', 'grant_expired')
    return {k: v for k, v in row['public_config'].items() if k not in stamps}


class IntegrationsTest(IntegrationsCase):
    def test_three_headings_in_order_and_browse_is_a_second_door_under_sources_only(self):
        # textContent, not inner_text: the label style uppercases on screen, and the source
        # string is what the shard names.
        heads = self.page.locator('h2').evaluate_all('els => els.map(e => e.textContent)')
        self.assertEqual(heads, ['Used by varic', 'Sources', 'Databases'], heads)
        # each group is a real section labelled by its heading
        for group in ('varic', 'sources', 'data'):
            self.expect(self.section(group)).to_have_count(1)
        # Two doors under Sources, in one row; Databases keeps one; Used by varic has none
        # (its slots are its doors). Wait for the doors: they render once the project's
        # mode is known (`doorsFor('')` promises nothing).
        browse = self.section('sources').get_by_role('button', name='Browse connections')
        self.expect(browse).to_be_visible()
        self.expect(self.page.get_by_role('button', name='Browse connections')).to_have_count(1)
        self.expect(
            self.section('data').get_by_role('button', name='Browse connections')
        ).to_have_count(0)
        self.expect(
            self.section('sources').get_by_role('button', name='Add MCP server')
        ).to_be_visible()
        self.expect(self.section('data').get_by_role('button', name='Add database')).to_be_visible()

    # ── Browse connections ────────────────────────────────────────────────────────

    def open_browse(self):
        self.section('sources').get_by_role('button', name='Browse connections').click()
        dialog = self.page.get_by_role('dialog')
        self.expect(dialog).to_be_visible()
        self.expect(dialog.get_by_text('Browse connections', exact=True)).to_be_visible()
        return dialog

    def test_browse_lists_the_presets_the_engine_serves_and_the_search_narrows_them(self):
        dialog = self.open_browse()
        search = dialog.get_by_role('searchbox').or_(
            dialog.get_by_role('textbox', name='Search integrations')
        )
        # One card per preset the engine serves, and the count is in the placeholder.
        served = harness.api_get(
            S['port'], f'/api/devtools/projects/{S["pid"]}/integrations/catalog/'
        )
        names = [p['name'] for p in served['presets']]
        self.assertIn('Sentry', names)
        self.assertGreater(len(names), 1)
        self.expect(search).to_have_attribute(
            'placeholder', f'Search {len(names)} integration{"" if len(names) == 1 else "s"}'
        )
        sentry = dialog.get_by_role('button', name=re.compile(r'^Sentry'))
        self.expect(sentry).to_be_visible()
        others = [
            dialog.get_by_role('button', name=re.compile(f'^{re.escape(n)}'))
            for n in names
            if n != 'Sentry'
        ]
        for card in others:
            self.expect(card).to_be_visible()
        self.expect(
            dialog.get_by_text('Errors and issues from your Sentry projects.')
        ).to_be_visible()
        # A LIST OF SERVERS AND NOTHING ELSE. The "Connect by address" row was cut from
        # this dialog: an address is what the door is for, and a second entrance inside
        # the list made two ways to do one thing on one screen.
        self.expect(
            dialog.get_by_role('button', name=re.compile(r'^Connect by address'))
        ).to_have_count(0)
        self.assertNotIn('Any server, by its address.', dialog.inner_text())
        # The card is not Connected before a save.
        self.expect(dialog.get_by_text('Connected', exact=True)).to_have_count(0)
        # "sen" narrows to Sentry: every other card leaves
        search.fill('sen')
        self.expect(sentry).to_be_visible()
        for card in others:
            self.expect(card).to_have_count(0)
        self.expect(dialog.get_by_text('Nothing by that name yet', exact=False)).to_have_count(0)
        # "datadog" is the empty state, and it sends the person back to the door rather
        # than growing one of its own.
        search.fill('datadog')
        self.expect(sentry).to_have_count(0)
        self.expect(
            dialog.get_by_text(
                'Nothing by that name yet. Close this and add the server by its address.'
            )
        ).to_be_visible()
        # and nothing in the empty state is a way in of its own
        self.expect(dialog.get_by_role('button', name=re.compile(r'address', re.I))).to_have_count(
            0
        )
        # The dialog never says the protocol's name: the door and the form do.
        self.assertNotIn('MCP', dialog.inner_text())
        dialog.get_by_role('button', name='Close', exact=True).click()
        self.expect(dialog).to_have_count(0)

    def test_picking_sentry_fills_the_form_and_the_person_types_only_the_token(self):
        # Capture the save on the wire: the secret is never readable back through the API,
        # so the request body is the only evidence the preset composed the header.
        posts = []
        self.page.on(
            'request',
            lambda r: (
                posts.append(r.post_data)
                if r.method == 'POST' and r.url.endswith(CONNECTIONS)
                else None
            ),
        )
        dialog = self.open_browse()
        dialog.get_by_role('button', name=re.compile(r'^Sentry')).click()
        # Sentry offers sign-in first; the token form is one click away.
        self.expect(
            dialog.get_by_role('button', name='Connect Sentry (opens your browser)')
        ).to_be_visible()
        dialog.get_by_role('button', name='Use a token instead').click()
        # The same form, started from the preset (the pane's header already names Sentry).
        self.expect(dialog.get_by_role('button', name='Start blank instead')).to_be_visible()
        self.expect(
            dialog.get_by_role('button', name=re.compile(r'Browse connections'))
        ).to_be_visible()
        name = dialog.get_by_label(re.compile(r'^Name'))
        address = dialog.get_by_label(re.compile(r'^Address'))
        self.expect(name).to_have_value('Sentry')
        self.expect(address).to_have_value('https://mcp.sentry.dev/mcp')
        self.expect(
            dialog.get_by_text('Add /your-org after /mcp to limit it to one organization.')
        ).to_be_visible()
        token = dialog.get_by_label(re.compile(r'^Sentry auth token'))
        self.expect(token).to_be_visible()
        self.expect(
            dialog.get_by_text(
                'Sentry → Account Settings → Personal Tokens. Needs org:read and project:read. '
                'Stored as a '
                'secret and never shown again.'
            )
        ).to_be_visible()
        # NO headers box: the preset composes the header.
        self.expect(dialog.get_by_role('textbox', name=re.compile(r'Headers'))).to_have_count(0)
        self.expect(
            dialog.get_by_text('Headers are stored as a secret', exact=False)
        ).to_have_count(0)
        # A blank token is refused by sentence, and nothing was sent.
        dialog.get_by_role('button', name='Save', exact=True).click()
        self.expect(dialog.get_by_text('Paste your Sentry auth token.')).to_be_visible()
        self.assertEqual(posts, [])
        token.fill('sntrys_e2e_token')
        dialog.get_by_role('button', name='Save', exact=True).click()
        self.expect(dialog).to_have_count(0)
        row = next((r for r in _rows() if r['name'] == 'Sentry'), None)
        self.assertIsNotNone(row, f'the save landed no row: {_rows()}')
        self.addCleanup(_delete, row['id'])
        self.assertEqual(row['integration'], 'http', row)
        self.assertEqual(row['public_config'].get('url'), 'https://mcp.sentry.dev/mcp', row)
        self.assertEqual(row['public_config'].get('preset'), 'sentry', row)
        self.assertEqual(row['secret_keys'], ['headers'], row)
        # THE WIRE. One POST, whose `headers` secret is the one line the preset composed.
        self.assertEqual(len(posts), 1, posts)
        body = json.loads(posts[0])
        self.assertEqual(body['integration'], 'http', body)
        self.assertEqual(
            body['public_config'],
            {'transport': 'http', 'url': 'https://mcp.sentry.dev/mcp', 'preset': 'sentry'},
            body,
        )
        headers = json.loads(body['secrets']['headers'])
        self.assertEqual(list(headers), ['Authorization'], headers)
        line = f'Authorization: {headers["Authorization"]}'
        self.assertTrue(line.startswith('Authorization: Sentry-Bearer '), line)
        self.assertEqual(headers['Authorization'], 'Sentry-Bearer sntrys_e2e_token')
        # WHAT JUST HAPPENED IS A TOAST IN THE CORNER, NOT A LINE AT THE TOP. It sits in
        # the lower-right of the viewport, below and right of the Sources heading it used
        # to push down, and it takes itself away.
        toast = self.page.get_by_text('Sentry saved.', exact=False)
        self.expect(toast).to_be_visible()
        box = toast.bounding_box()
        view = self.page.viewport_size
        self.assertGreater(box['y'], view['height'] / 2, box)
        self.assertGreater(box['x'], view['width'] / 2, box)
        self.expect(toast).to_have_count(0)  # gone on its own, no press
        # The page: under Sources as `Sentry · mcp.sentry.dev`, supported (a menu with more
        # than Remove), never "Not supported".
        sources = self.section('sources')
        self.expect(sources.get_by_text('Sentry', exact=False)).to_be_visible()
        self.expect(sources.get_by_text('mcp.sentry.dev', exact=False)).to_be_visible()
        self.expect(sources.get_by_text('Not supported', exact=False)).to_have_count(0)
        self.expect(self.section('data').get_by_text('Sentry', exact=False)).to_have_count(0)
        sources.get_by_role('button', name='Sentry actions').click()
        items = self.page.get_by_role('menuitem').all_inner_texts()
        self.assertIn('Remove', items, items)
        self.assertIn('Turn off', items, items)
        self.page.keyboard.press('Escape')
        # Reopen Browse: the card says Connected, and is still a button.
        dialog = self.open_browse()
        card = dialog.get_by_role('button', name=re.compile(r'^Sentry'))
        self.expect(card).to_be_visible()
        self.expect(card.get_by_text('Connected', exact=True)).to_be_visible()
        self.expect(card).to_be_enabled()

    def test_start_blank_instead_is_the_blank_form_with_the_headers_box(self):
        dialog = self.open_browse()
        dialog.get_by_role('button', name=re.compile(r'^Sentry')).click()
        dialog.get_by_role('button', name='Use a token instead').click()
        self.expect(dialog.get_by_label(re.compile(r'^Sentry auth token'))).to_be_visible()
        dialog.get_by_role('button', name='Start blank instead').click()
        self.expect(dialog.get_by_text('Starting from', exact=False)).to_have_count(0)
        self.expect(dialog.get_by_label(re.compile(r'^Sentry auth token'))).to_have_count(0)
        self.expect(dialog.get_by_role('textbox', name=re.compile(r'^Headers'))).to_be_visible()
        self.expect(
            dialog.get_by_text('Headers are stored as a secret and never shown again.')
        ).to_be_visible()
        self.expect(dialog.get_by_label(re.compile(r'^Name'))).to_have_value('')
        self.expect(dialog.get_by_label(re.compile(r'^Address'))).to_have_value('')
        # and the way back to the list is still there — the list, which is cards only
        dialog.get_by_role('button', name=re.compile(r'Browse connections')).click()
        self.expect(dialog.get_by_role('button', name=re.compile(r'^Sentry'))).to_be_visible()
        self.expect(
            dialog.get_by_role('button', name=re.compile(r'^Connect by address'))
        ).to_have_count(0)

    def test_add_mcp_server_saves_a_row_under_sources(self):
        self.expect(self.section('sources').get_by_text('No MCP servers yet.')).to_be_visible()
        self.section('sources').get_by_role('button', name='Add MCP server').click()
        dialog = self.page.get_by_role('dialog')
        self.expect(dialog).to_be_visible()
        # By role and a leading match: the required marker joins the accessible name, and
        # the headers textarea's label also contains "Name" ("… Name: value").
        name = dialog.get_by_role('textbox', name=re.compile(r'^Name'))
        address = dialog.get_by_role('textbox', name=re.compile(r'^Address'))
        self.expect(address).to_be_visible()
        name.fill('acme logs')
        # A closed port: nothing here dials, and the row must save whether or not it answers.
        address.fill('http://127.0.0.1:1/mcp')
        dialog.get_by_role('button', name='Save', exact=True).click()
        self.expect(dialog).to_have_count(0)
        row = next((r for r in _rows() if r['name'] == 'acme logs'), None)
        self.assertIsNotNone(row, f'the save landed no row: {_rows()}')
        self.addCleanup(_delete, row['id'])
        self.assertEqual(row['integration'], 'http', row)
        self.assertEqual(row['public_config'].get('url'), 'http://127.0.0.1:1/mcp', row)
        # and the page files it under Sources, not Databases
        self.expect(self.section('sources').get_by_text('acme logs', exact=False)).to_be_visible()
        self.expect(self.section('data').get_by_text('acme logs', exact=False)).to_have_count(0)
        self.expect(self.section('sources').get_by_text('No MCP servers yet.')).to_have_count(0)

    def test_a_local_project_adds_a_database_and_the_row_lands_under_data(self):
        data = self.section('data')
        self.expect(data.get_by_text('No databases yet.')).to_be_visible()
        data.get_by_role('button', name='Add database').click()
        dialog = self.page.get_by_role('dialog')
        self.expect(dialog).to_be_visible()
        # Titled after the DOOR, not the card; the line says what the thing is for; the
        # engine is a real SELECT above the fields, opened on Postgres (R385).
        self.expect(dialog.get_by_text('Add database', exact=True)).to_be_visible()
        self.expect(dialog.get_by_text('A database your steps can query.')).to_be_visible()
        engine = dialog.get_by_role('combobox', name='Engine')
        self.expect(engine).to_have_count(1)
        # THE DESIGN SYSTEM'S DROPDOWN, NOT A NATIVE ONE. A browser draws `<option>` as OS
        # text, so a native control carries none of this system's type, spacing or dark
        # palette. The trigger is a button showing the chosen engine's name.
        self.assertEqual(engine.evaluate('el => el.tagName'), 'BUTTON')
        self.expect(engine).to_have_text('Postgres')
        self.assertNotIn('Query nodes and migrations', dialog.inner_text())
        self.assertNotIn('The only engine that runs today', dialog.inner_text())
        engine_y = engine.bounding_box()['y']
        host_y = dialog.get_by_label(re.compile(r'^Host')).bounding_box()['y']
        self.assertLess(engine_y, host_y, 'the Engine select sits above the host field')
        # By label: `Field` wires label→input, and the password input has no textbox role.
        dialog.get_by_label(re.compile(r'^Name')).fill('prod-db')
        dialog.get_by_label(re.compile(r'^Host')).fill('127.0.0.1')
        dialog.get_by_label(re.compile(r'^Port')).fill('5432')
        dialog.get_by_label(re.compile(r'^Database name')).fill('app')
        dialog.get_by_label(re.compile(r'^User')).fill('varic_ro')
        dialog.get_by_label(re.compile(r'^Password')).fill('hunter2')
        dialog.get_by_role('button', name='Save and check', exact=True).click()
        self.expect(dialog).to_have_count(0)
        row = next((r for r in _rows() if r['name'] == 'prod-db'), None)
        self.assertIsNotNone(row, f'the save landed no row: {_rows()}')
        self.addCleanup(_delete, row['id'])
        self.assertEqual(row['integration'], 'database', row)
        self.assertEqual(
            _settings(row),
            {
                'engine': 'postgres',
                'host': '127.0.0.1',
                'port': '5432',
                'database': 'app',
                'user': 'varic_ro',
            },
            row,
        )
        self.assertEqual(row['secret_keys'], ['password'], row)
        # and the page files it under Databases, as `name · Postgres`, not under Sources
        self.expect(data.get_by_text('prod-db', exact=False)).to_be_visible()
        self.expect(data.get_by_text('Postgres', exact=False)).to_be_visible()
        # nothing answers there: saved all the same, and the row says why it does not work
        self.assertEqual(row['state'], 'invalid', row)
        self.expect(data.get_by_text('Rejected', exact=False)).to_be_visible()
        self.expect(data.get_by_text('No databases yet.')).to_have_count(0)
        self.expect(self.section('sources').get_by_text('prod-db', exact=False)).to_have_count(0)
        # the Sources door is on both planes and stays
        self.expect(
            self.section('sources').get_by_role('button', name='Add MCP server')
        ).to_be_visible()

    def test_choosing_mysql_in_the_engine_select_saves_a_mysql_row(self):
        """R385: the select offers exactly what this plane's registry serves — read here
        over the same catalog route the page uses — and the chosen engine is what the row
        stores and what its line reads."""
        catalog = harness.api_get(
            S['port'], f'/api/devtools/projects/{S["pid"]}/integrations/catalog/'
        )
        # The engines, then the servers Varic runs for a connection (MongoDB, R841).
        served = catalog['engines'] + catalog.get('hosted', [])
        self.assertIn('mysql', [e['id'] for e in served], served)
        self.section('data').get_by_role('button', name='Add database').click()
        dialog = self.page.get_by_role('dialog')
        engine = dialog.get_by_role('combobox', name='Engine')
        # Disabled until the catalog has answered — never an empty list — then exactly the
        # registry's engines, by name, in its order.
        self.expect(engine).to_be_enabled()
        # Open it: exactly the registry's engines, by name, in its order. The list is
        # portalled into the modal's own container, so it is read from the page.
        engine.click()
        options = self.page.get_by_role('option')
        self.expect(options).to_have_count(len(served))
        self.assertEqual(
            [t.strip() for t in options.all_text_contents()], [e['name'] for e in served]
        )
        self.page.get_by_role('option', name='MySQL', exact=True).click()
        self.expect(engine).to_have_text('MySQL')
        # the port follows the chosen engine's default, from the same answer
        mysql = next(e for e in served if e['id'] == 'mysql')
        self.expect(dialog.get_by_label(re.compile(r'^Port'))).to_have_attribute(
            'placeholder', str(mysql['default_port'])
        )
        dialog.get_by_label(re.compile(r'^Name')).fill('orders-db')
        dialog.get_by_label(re.compile(r'^Host')).fill('127.0.0.1')
        dialog.get_by_label(re.compile(r'^Database name')).fill('orders')
        dialog.get_by_label(re.compile(r'^User')).fill('varic_ro')
        dialog.get_by_label(re.compile(r'^Password')).fill('hunter2')
        dialog.get_by_role('button', name='Save and check', exact=True).click()
        self.expect(dialog).to_have_count(0)
        row = next((r for r in _rows() if r['name'] == 'orders-db'), None)
        self.assertIsNotNone(row, f'the save landed no row: {_rows()}')
        self.addCleanup(_delete, row['id'])
        self.assertEqual(row['integration'], 'database', row)
        self.assertEqual(
            _settings(row),
            {'engine': 'mysql', 'host': '127.0.0.1', 'database': 'orders', 'user': 'varic_ro'},
            row,
        )
        self.assertEqual(row['secret_keys'], ['password'], row)
        data = self.section('data')
        self.expect(data.get_by_text('orders-db', exact=False)).to_be_visible()
        self.expect(data.get_by_text('MySQL', exact=False)).to_be_visible()
        self.assertEqual(row['state'], 'invalid', row)
        self.assertNotIn('Not supported', data.inner_text())

    def test_the_word_MCP_is_on_the_sources_group_and_on_no_row(self):
        row = harness.api_post(
            S['port'],
            CONNECTIONS,
            {
                'project_id': S['pid'],
                'integration': 'http',
                'name': 'sentry',
                'public_config': {'transport': 'http', 'url': 'http://127.0.0.1:2/mcp'},
                'secrets': {},
            },
        )
        self.addCleanup(_delete, row['id'])
        self.open()
        # Read the section only once it is whole: the row waits on the connections list and
        # the door on the project's mode (`doorsFor('')` promises nothing), and a text read
        # in between counts a page that has not finished arriving.
        self.expect(self.section('sources').get_by_text('sentry', exact=False)).to_be_visible()
        self.expect(
            self.section('sources').get_by_role('button', name='Add MCP server')
        ).to_be_visible()
        sources = self.section('sources').inner_text()
        # The line and the door, and nothing else: with a row present the empty line is gone,
        # so a third occurrence would be the row's own sentence saying it.
        self.assertEqual(sources.count('MCP'), 2, sources)
        self.assertIn('sentry', sources)
        self.assertIn('Saved — no check for this one', sources)
        for group in ('varic', 'data'):
            self.assertNotIn('MCP', self.section(group).inner_text(), group)

    def test_a_row_whose_vendor_was_cut_reads_not_supported_and_offers_only_remove(self):
        row = harness.api_post(
            S['port'],
            CONNECTIONS,
            {
                'project_id': S['pid'],
                'integration': 'datadog',
                'name': 'dd-prod',
                'public_config': {},
                'secrets': {'api_key': 'x'},
            },
        )
        self.addCleanup(_delete, row['id'])
        self.open()
        data = self.section('data')
        self.expect(data.get_by_text('dd-prod', exact=False)).to_be_visible()
        self.expect(data.get_by_text('Not supported — remove it')).to_be_visible()
        self.expect(self.section('varic').get_by_text('dd-prod', exact=False)).to_have_count(0)
        # no inline remedy, no Fix
        self.expect(data.get_by_role('button', name='Check now')).to_have_count(0)
        self.expect(data.get_by_role('button', name='Fix')).to_have_count(0)
        data.get_by_role('button', name='dd-prod actions').click()
        items = self.page.get_by_role('menuitem').all_inner_texts()
        self.assertEqual(items, ['Remove'], items)


if __name__ == '__main__':
    unittest.main()
