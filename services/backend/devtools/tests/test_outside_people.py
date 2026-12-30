"""People who ask agents from outside the app: one row per channel person, linked to a member
only when the channel vouches for them and exactly one active member proved that email; an
admin's link or unlink stands; a member who proves the email or joins later is matched then.
GitHub and generic webhooks hand over their sender as a claim.

Run: SQLITE_LANE_ALL=1 bash infra/scripts/backend_tests_sqlite.sh devtools.tests.test_outside_people
"""

from datetime import timedelta

from django.contrib.auth.models import User
from django.db import transaction
from django.test import tag
from django.utils import timezone

from devtools import outside_people
from devtools.factories import workspace_for
from devtools.models import (
    AgentUsage,
    EmailVerification,
    OutsidePerson,
    WorkspaceInvite,
    WorkspaceMembership,
)
from devtools.tests.test_agent_usage_people import PersonCase
from devtools.tests.test_agents_gh_trigger import PR
from devtools.tests.test_cloud_agents import AgentCase

Status = WorkspaceMembership.Status
RAHUL = outside_people.claim('slack', 'U5', 'Rahul', 'rahul@acme.io', vouched=True)


@tag('desktop')
class RecordTests(PersonCase):
    def setUp(self):
        super().setUp()
        self.ws = self.project.workspace_id

    def test_the_same_person_again_is_one_row_with_what_they_said_last(self):
        first = outside_people.record(self.ws, RAHUL)
        again = outside_people.record(self.ws, {**RAHUL, 'name': 'Rahul K', 'email': ''})
        self.assertEqual(first.pk, again.pk)
        self.assertEqual((again.name, again.email), ('Rahul K', 'rahul@acme.io'))
        self.assertGreaterEqual(again.last_seen, first.last_seen)
        self.assertEqual(OutsidePerson.objects.count(), 1)
        other = outside_people.record(self.ws, {**RAHUL, 'via': 'teams'})
        self.assertNotEqual(other.pk, first.pk)

    def test_no_ref_is_no_one(self):
        self.assertIsNone(outside_people.record(self.ws, {**RAHUL, 'ref': ''}))

    def test_an_unvouched_claim_never_downgrades_or_rewrites_a_vouched_person(self):
        outside_people.record(self.ws, RAHUL)
        p = outside_people.record(self.ws, {**RAHUL, 'email': 'evil@x.io', 'vouched': False})
        self.assertEqual((p.vouched, p.email), (True, 'rahul@acme.io'))

    def test_an_unvouched_claim_undoes_a_match_by_email_but_never_an_admin_link(self):
        self.member('rahul', 'rahul@acme.io')
        outside_people.record(self.ws, RAHUL)
        p = outside_people.record(self.ws, {**RAHUL, 'vouched': False})
        self.assertEqual((p.vouched, p.user_id, p.linked_how), (False, None, ''))
        p.refresh_from_db()
        self.assertEqual((p.vouched, p.user_id), (False, None))
        other = self.member('other', 'other@acme.io')
        outside_people.link(outside_people.record(self.ws, RAHUL), other)
        p = outside_people.record(self.ws, {**RAHUL, 'vouched': False})
        self.assertEqual((p.user_id, p.linked_how), (other.pk, 'admin'))

    def test_emails_match_whatever_their_case_or_unicode_form(self):
        rahul = self.member('rahul', 'rahul@acme.io')
        p = outside_people.record(self.ws, {**RAHUL, 'email': '\uff32ahul@ACME.io'})
        self.assertEqual((p.user_id, p.email), (rahul.pk, 'rahul@acme.io'))

    def test_a_person_whose_matched_member_is_deleted_is_matched_again(self):
        rahul = self.member('rahul', 'rahul@acme.io')
        p = outside_people.record(self.ws, RAHUL)
        rahul.delete()
        p.refresh_from_db()
        self.assertEqual((p.user_id, p.linked_how), (None, 'auto'))
        again = self.member('rahul2', 'Rahul@acme.io')
        p.refresh_from_db()
        self.assertEqual(p.user_id, again.pk)

    def test_a_vouched_person_links_to_the_one_member_with_that_proved_email(self):
        rahul = self.member('rahul', 'Rahul@Acme.io')
        p = outside_people.record(self.ws, RAHUL)
        self.assertEqual((p.user_id, p.linked_how), (rahul.pk, 'auto'))

    def test_no_link_when_unvouched_unproved_or_not_active(self):
        self.member('a', 'free@acme.io')
        EmailVerification.objects.create(user=self.member('b', 'unproved@acme.io'),
                                         email='unproved@acme.io', code='1', token='t')  # fmt: skip
        self.member('c', 'invited@acme.io', Status.INVITED)
        for n, (email, vouched) in enumerate([('free@acme.io', False), ('unproved@acme.io', True),
                                              ('invited@acme.io', True)]):  # fmt: skip
            said = {**RAHUL, 'ref': f'U{n}', 'email': email, 'vouched': vouched}
            self.assertIsNone(outside_people.record(self.ws, said).user_id, email)

    def test_an_admin_link_and_unlink_survive_the_next_message(self):
        self.member('rahul', 'rahul@acme.io')
        other = self.member('other', 'other@acme.io')
        p = outside_people.link(outside_people.record(self.ws, RAHUL), other)
        self.assertEqual(outside_people.record(self.ws, RAHUL).user_id, other.pk)
        outside_people.unlink(p)
        again = outside_people.record(self.ws, RAHUL)
        self.assertEqual((again.user_id, again.linked_how), (None, 'admin'))

    def test_a_member_who_proves_the_email_later_is_linked_then(self):
        rahul = self.member('rahul', 'rahul@acme.io')
        ev = EmailVerification.objects.create(user=rahul, email='rahul@acme.io', code='1',
                                              token='t')  # fmt: skip
        p = outside_people.record(self.ws, RAHUL)
        self.assertIsNone(p.user_id)
        outside_people.record(self.ws, {**RAHUL, 'ref': 'W1', 'via': 'webhook', 'vouched': False})
        ev.verified_at = ev.created_at
        ev.save(update_fields=['verified_at', 'updated_at'])
        p.refresh_from_db()
        self.assertEqual((p.user_id, p.linked_how), (rahul.pk, 'auto'))
        self.assertIsNone(OutsidePerson.objects.get(ref='W1').user_id)

    def test_a_person_who_joins_by_invite_is_linked_then(self):
        rahul = User.objects.create_user('rahul', 'rahul@acme.io', 'pw')
        p = outside_people.record(self.ws, RAHUL)
        invite = WorkspaceInvite.objects.create(workspace_id=self.ws, email='rahul@acme.io',
                                                token='tok', created_by=self.user,
                                                expires_at=timezone.now() + timedelta(days=7))  # fmt: skip
        with transaction.atomic():
            invite.redeem(rahul)
        p.refresh_from_db()
        self.assertEqual(p.user_id, rahul.pk)

    def test_joining_another_workspace_links_no_one_here(self):
        rahul = User.objects.create_user('rahul', 'rahul@acme.io', 'pw')
        p = outside_people.record(self.ws, RAHUL)
        elsewhere = workspace_for(User.objects.create_user('o', 'o@t.com', 'pw'))
        WorkspaceMembership.objects.create(workspace=elsewhere, user=rahul, status=Status.ACTIVE)
        p.refresh_from_db()
        self.assertIsNone(p.user_id)

    def test_a_label_says_whose_run_it_was(self):
        p = outside_people.record(self.ws, RAHUL)
        self.assertEqual(outside_people.label(p), 'Rahul (Slack, no account)')
        hook = outside_people.record(self.ws, outside_people.claim('webhook', 'b', 'ci-bot'))
        self.assertEqual(outside_people.label(hook), 'ci-bot (Webhook, not verified)')
        self.user.first_name = 'Ana'
        outside_people.link(p, self.user)
        self.assertEqual(outside_people.label(p), 'Ana')


@tag('desktop')
class WebhookClaimTests(AgentCase):
    def hook(self, **config):
        return self.post('/api/agents/triggers/', {'agent_id': self.agent['id'], 'kind': 'webhook',
                                                   'config': config})  # fmt: skip

    def make(self):
        return self.hook(github={'event': 'pull_request', 'repo': 'acme/web'})

    def deliver(self, url, body, delivery='d1'):
        path = url.split('://', 1)[1].split('/', 1)[1]
        return self.post(f'/{path}', body, HTTP_X_GITHUB_EVENT='pull_request',
                         HTTP_X_GITHUB_DELIVERY=delivery)  # fmt: skip

    def test_github_s_sender_is_a_vouched_person_with_no_email_who_never_links(self):
        url = self.make().json()['url']
        hit = self.deliver(url, {**PR, 'sender': {'id': 42, 'login': 'rahul', 'type': 'User'}})
        p = OutsidePerson.objects.get()
        self.assertEqual((p.via, p.ref, p.name, p.email, p.vouched, p.user_id),
                         ('github', '42', 'rahul', '', True, None))  # fmt: skip
        row = AgentUsage.objects.filter(turn_id=hit.json()['turn_id']).first()
        self.assertTrue(row is None or row.person_id == p.pk)
        self.deliver(
            url, {**PR, 'sender': {'id': 7, 'login': 'x[bot]', 'type': 'Bot'}}, delivery='d2'
        )
        self.assertEqual(OutsidePerson.objects.count(), 1)

    def test_a_webhook_names_its_person_only_by_its_mapping_and_unvouched(self):
        self.user.first_name = 'x'
        plain = self.hook(prompt='go').json()['url']
        self.deliver(plain, {'user': {'id': 'u1', 'email': 'a@t.com'}})
        self.assertFalse(OutsidePerson.objects.exists())
        mapped = self.hook(prompt='go', person={'ref': 'user.id', 'email': 'user.email',
                                                'name': 'user.name'}).json()  # fmt: skip
        self.deliver(mapped['url'], {'user': {'id': 'u1', 'email': 'a@t.com', 'name': 'Ana'}})
        p = OutsidePerson.objects.get()
        self.assertEqual((p.via, p.ref, p.name, p.email, p.vouched, p.user_id),
                         ('webhook', 'u1', 'Ana', 'a@t.com', False, None))  # fmt: skip
        self.assertEqual(mapped['config']['person']['ref'], 'user.id')

    def test_a_bad_mapping_or_one_on_another_kind_is_refused(self):
        for config in ({'person': {'email': 'user.email'}}, {'person': {'ref': 'a b'}},
                       {'person': {'ref': 'id', 'phone': 'p'}}):  # fmt: skip
            self.assertEqual(self.hook(**config).status_code, 400, config)
        r = self.post('/api/agents/triggers/', {'agent_id': self.agent['id'], 'kind': 'schedule',
                                                'config': {'prompt': 'x', 'cron': '0 9 * * *',
                                                           'person': {'ref': 'id'}}})  # fmt: skip
        self.assertEqual(r.status_code, 400)
