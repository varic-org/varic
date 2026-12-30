"""A workspace's outside people: who asked its agents from a channel, and which member each
counts as. Owners and admins only."""

from datetime import timedelta

from django.db.models import Count, Q
from django.utils import timezone
from ninja.errors import HttpError

from .. import api, outside_people
from ..models import OutsidePerson, WorkspaceMembership
from ..schemas import OutsidePersonLink, OutsidePersonOut

router = api.router
LIMIT = 200


def _out(p) -> OutsidePersonOut:
    u = p.user
    member = u and {'user_id': u.pk, 'name': u.get_full_name() or u.username, 'email': u.email}
    return OutsidePersonOut(
        id=p.pk, name=p.name, via=p.via, email=p.email, vouched=p.vouched, member=member,
        linked_how=p.linked_how, runs_30d=getattr(p, 'runs_30d', 0),
        last_seen=p.last_seen.isoformat(),
    )  # fmt: skip


def _rows(ws):
    since = timezone.now() - timedelta(days=30)
    return (
        OutsidePerson.objects.filter(workspace=ws)
        .select_related('user')
        .annotate(runs_30d=Count('usage_rows', filter=Q(usage_rows__ended_at__gte=since)))
    )


def _person(request, workspace_id: int, person_id: int):
    ws = api._workspace_admin_or_403(request, workspace_id)
    p = _rows(ws).filter(pk=person_id).first()
    if p is None:
        raise HttpError(404, 'No such person.')
    return p


@router.get('/workspaces/{workspace_id}/outside-people/', response=list[OutsidePersonOut])
def list_outside_people(request, workspace_id: int, q: str = '', linked: str = ''):
    ws = api._workspace_admin_or_403(request, workspace_id)
    rows = _rows(ws)
    if q := q.strip():
        rows = rows.filter(Q(name__icontains=q) | Q(email__icontains=q) | Q(ref__icontains=q))
    if linked in ('yes', 'no'):
        rows = rows.filter(user__isnull=linked == 'no')
    return [_out(p) for p in rows[:LIMIT]]


@router.post('/workspaces/{workspace_id}/outside-people/{person_id}/link/',
             response=OutsidePersonOut)  # fmt: skip
def link_outside_person(request, workspace_id: int, person_id: int, data: OutsidePersonLink):
    p = _person(request, workspace_id, person_id)
    if not p.vouched:
        raise HttpError(400, "Webhooks don't prove who sent them, so this person can't be linked.")
    m = (
        WorkspaceMembership.objects.filter(
            workspace_id=workspace_id, user_id=data.user_id,
            status=WorkspaceMembership.Status.ACTIVE,
        ).select_related('user').first()
    )  # fmt: skip
    if m is None:
        raise HttpError(400, 'Pick an active member of this workspace.')
    return _out(outside_people.link(p, m.user))


@router.post('/workspaces/{workspace_id}/outside-people/{person_id}/unlink/',
             response=OutsidePersonOut)  # fmt: skip
def unlink_outside_person(request, workspace_id: int, person_id: int):
    return _out(outside_people.unlink(_person(request, workspace_id, person_id)))
