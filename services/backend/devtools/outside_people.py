"""People who ask agents from outside the app. Every channel hands over one claim -- {via, ref,
name, email, vouched} -- and `record` keeps one row per (workspace, via, ref). Only a vouched
claim (the channel signs who sent it) is linked to a member, and only by a verified email that
exactly one active member has. An admin's link or unlink stands until an admin changes it."""

from __future__ import annotations

import unicodedata

from django.contrib.auth import get_user_model
from django.utils import timezone

from agents_core.triggers import FIELD_PATH

from .models import OutsidePerson, Workspace, WorkspaceMembership

LinkedHow = OutsidePerson.LinkedHow
VIA = {'slack': 'Slack', 'teams': 'Teams', 'github': 'GitHub', 'webhook': 'Webhook'}
PERSON_FIELDS = ('ref', 'name', 'email')


def via_label(via: str) -> str:
    return VIA.get(via) or via[:1].upper() + via[1:]


def claim(via: str, ref, name='', email='', vouched=False) -> dict:
    return {'via': via, 'ref': str(ref or ''), 'name': name or '', 'email': email or '',
            'vouched': vouched}  # fmt: skip


def email_key(email) -> str:
    """An email as matched: NFKC-normalised and casefolded, so look-alike forms are one address."""
    return unicodedata.normalize('NFKC', str(email or '')).casefold().strip()


def member_for(workspace_id: int, email: str):
    """The one active member of the workspace with this email, proved if it was ever asked to be
    (`api.core_projects._email_verified`); None for none or several."""
    if not (key := email_key(email)):
        return None
    members = get_user_model().objects.filter(
        workspace_memberships__workspace_id=workspace_id,
        workspace_memberships__status=WorkspaceMembership.Status.ACTIVE,
    ).exclude(email_verification__isnull=False, email_verification__verified_at__isnull=True)  # fmt: skip
    found = [u for u in members.exclude(email='') if email_key(u.email) == key][:2]
    return found[0] if len(found) == 1 else None


def find(workspace_id: int, said: dict) -> OutsidePerson | None:
    """The person recorded for a channel's claim, as it stands; None when none is."""
    key = {'via': str(said.get('via') or '')[:20], 'ref': str(said.get('ref') or '')[:64]}
    return (
        OutsidePerson.objects.filter(workspace_id=workspace_id, **key)
        .select_related('user')
        .first()
    )


def record(workspace_id: int, said: dict) -> OutsidePerson | None:
    """Upsert the person a channel names; None when it names no one. An unvouched claim never
    rewrites what a vouched claim said; it does undo a match by email (the channel no longer
    vouches for who it is), never an admin's link."""
    via, ref = str(said.get('via') or '')[:20], str(said.get('ref') or '')[:64]
    if not via or not ref:
        return None
    name, email = str(said.get('name') or '')[:200], email_key(said.get('email'))[:254]
    vouched, now = bool(said.get('vouched')), timezone.now()
    p, created = OutsidePerson.objects.get_or_create(
        workspace_id=workspace_id, via=via, ref=ref,
        defaults={'name': name, 'email': email, 'vouched': vouched, 'last_seen': now},
    )  # fmt: skip
    if not created:
        if vouched or not p.vouched:
            p.name, p.email = name or p.name, email or p.email
        if not vouched and p.linked_how == LinkedHow.AUTO:
            p.vouched, p.user, p.linked_how = False, None, LinkedHow.NONE
        p.vouched, p.last_seen = p.vouched or vouched, now
        p.save(update_fields=['name', 'email', 'vouched', 'user', 'linked_how', 'last_seen',
                              'updated_at'])  # fmt: skip
    auto_link(p)
    return p


def auto_link(p: OutsidePerson) -> bool:
    if p.user_id or not p.vouched or p.linked_how == LinkedHow.ADMIN:
        return False
    user = member_for(p.workspace_id, p.email)
    if user is None:
        return False
    p.user, p.linked_how = user, LinkedHow.AUTO
    p.save(update_fields=['user', 'linked_how', 'updated_at'])
    return True


def link(p: OutsidePerson, user) -> OutsidePerson:
    p.user, p.linked_how = user, LinkedHow.ADMIN
    p.save(update_fields=['user', 'linked_how', 'updated_at'])
    return p


def unlink(p: OutsidePerson) -> OutsidePerson:
    p.user, p.linked_how = None, LinkedHow.ADMIN
    p.save(update_fields=['user', 'linked_how', 'updated_at'])
    return p


def allows(agent, person: OutsidePerson | None) -> bool:
    """Whether the agent answers this person asking from outside the app: anyone, unless its
    workspace takes members only -- then only a vouched person linked to an active member now."""
    if agent.workspace.outside_access == Workspace.OutsideAccess.ANYONE:
        return True
    return bool(person and person.vouched and person.user_id) and WorkspaceMembership.objects.filter(
        workspace_id=agent.workspace_id, user_id=person.user_id,
        status=WorkspaceMembership.Status.ACTIVE,
    ).exists()  # fmt: skip


def on_member_ready(user, workspace_id: int | None = None) -> None:
    """A member proved their email or became active: match the people waiting on that email,
    and those whose matched member is gone."""
    if not (key := email_key(user.email)):
        return
    waiting = OutsidePerson.objects.filter(
        user__isnull=True, vouched=True, linked_how__in=(LinkedHow.NONE, LinkedHow.AUTO), email=key
    )
    if workspace_id is not None:
        waiting = waiting.filter(workspace_id=workspace_id)
    for p in waiting:
        auto_link(p)


def _at(payload, path: str):
    value = payload
    for key in path.split('.'):
        value = value.get(key) if isinstance(value, dict) else None
    return value


def from_webhook(mapping, payload) -> dict | None:
    """A generic webhook's claim, by the trigger's `person` mapping (field -> JSON path). A
    webhook proves nothing about who sent it: never vouched."""
    if not isinstance(mapping, dict) or not isinstance(payload, dict):
        return None
    got = {f: _at(payload, mapping[f]) for f in PERSON_FIELDS if mapping.get(f)}
    said = {f: str(v) for f, v in got.items() if isinstance(v, (str, int)) and str(v)}
    if not said.get('ref'):
        return None
    return claim('webhook', said['ref'], said.get('name', ''), said.get('email', ''))


def from_github(payload) -> dict | None:
    """GitHub's sender of a webhook event (an app's bot is no one): its id and login, never an email."""
    sender = payload.get('sender') if isinstance(payload, dict) else None
    if not isinstance(sender, dict) or not sender.get('id') or sender.get('type') == 'Bot':
        return None
    return claim('github', sender['id'], str(sender.get('login') or ''), vouched=True)


def check_mapping(mapping) -> None:
    """A webhook trigger's `person` mapping: ref required, each a dotted field path."""
    ok = (isinstance(mapping, dict) and mapping.get('ref') and not set(mapping) - set(PERSON_FIELDS)
          and all(isinstance(v, str) and FIELD_PATH.fullmatch(v) for v in mapping.values()))  # fmt: skip
    if not ok:
        raise ValueError('"person" maps ref (required), name and email to fields, e.g. '
                         '{"ref": "user.id", "email": "user.email"}.')  # fmt: skip


def label(p: OutsidePerson | None) -> str:
    """How a run's person reads: the linked member's name, else theirs with where they asked."""
    if p is None:
        return ''
    if p.user_id:
        return p.user.get_full_name() or p.user.username
    name = p.name or p.email or f'{via_label(p.via)} user {p.ref}'
    return f'{name} ({via_label(p.via)}, {"no account" if p.vouched else "not verified"})'
