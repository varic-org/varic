"""The cloud half of "how do I run this project": read for the workspace, write for the owner.

`router` IS api.py's router, so these register on import. Every shared name is read as
`api.<name>` — one address per helper, never a by-value import, so a test patching it on
`devtools.api` reaches the real call site.

Three rules the routes enforce rather than document:

* **The whole workspace reads; only the owner writes.** That is the rulebook's precedent, and
  sharing being workspace-scoped is what makes teammate #2 anyone added on any day, rather than
  a person somebody has to find first.
* **`ok` is never accepted from a client.** A recipe arrives with its verification, and the
  route refuses anything whose end predicate did not pass in the run that produced it (R370).
* **A non-owner's capture becomes a PROPOSAL, never a write.** Repair proposes; a human
  blesses. The owner's recipe is untouched until they accept.
"""

from django.utils import timezone
from ninja.errors import HttpError

from .. import api
from ..models import ProjectSetupRecipe
from ..schemas import SetupRecipeIn, SetupReplayIn

router = api.router


def _out(row) -> dict:
    """The view-model. `None` is a real answer — this project has no recipe yet."""
    if row is None:
        return {
            'recipe': None,
            'verified_status': 'never',
            'verified_at': None,
            'verified_by': '',
            'machine': {},
            'replays': [],
            'proposal': None,
            'runbook': '',
            'plan': None,
        }
    return {
        'recipe': row.recipe or None,
        'verified_status': row.verified_status,
        'verified_at': row.verified_at.isoformat() if row.verified_at else None,
        'verified_by': getattr(row.verified_by, 'email', '') or '',
        'machine': row.verified_machine or {},
        'replays': row.replays or [],
        # Setup v2. A cloud project has no checkout to keep these in, so the row IS the
        # artifact rather than a mirror of a file -- see the model for why that is not the
        # same decision as mirroring a LOCAL project's files, which an invariant forbids.
        'runbook': row.runbook or '',
        'plan': row.plan or None,
        'proposal': None
        if row.proposed_recipe is None
        else {
            'recipe': row.proposed_recipe,
            'by': getattr(row.proposed_by, 'email', '') or '',
            'at': row.proposed_at.isoformat() if row.proposed_at else None,
        },
    }


def _verified_ok(recipe: dict) -> bool:
    """Whether this recipe carries EVIDENCE that it ran, not whether it says it did.

    It used to read back the very field the client supplied, and the route then stamped that
    as server truth -- so a PUT asserting `verified.status == 'ok'` with an EMPTY end
    predicate was stored as verified and served to the whole workspace. The local plane has
    always refused that shape (`predicates.evaluate_all` calls an empty set "nothing defines
    what working means"); this is the same rule on the cloud side of the wire.
    """
    recipe = recipe or {}
    if (recipe.get('verified') or {}).get('status') != 'ok':
        return False
    end = recipe.get('end_predicate')
    if not isinstance(end, list) or not end:
        return False
    return all(isinstance(p, dict) and p.get('kind') for p in end)


@router.get('/projects/{project_id}/setup-recipe/')
def get_setup_recipe(request, project_id: int):
    """How this project runs. Readable by anyone in the workspace, which is the point (D5).

    This is the ONE downward path: a cloud project opened in the desktop app reads this row on
    project open, a single GET, so a teammate's machine starts from what already worked.
    """
    project = api.get_project_or_404(request, project_id)
    return _out(ProjectSetupRecipe.objects.filter(project=project).first())


@router.put('/projects/{project_id}/setup-recipe/')
def put_setup_recipe(request, project_id: int, payload: SetupRecipeIn):
    """Record a verified recipe. The owner writes; anyone else proposes.

    A payload whose own verification is not `ok` is refused outright. The client cannot talk
    this route into recording a setup that did not work, which is what makes R370 a property of
    the system rather than of one screen's button.
    """
    project = api.get_project_or_404(request, project_id)
    recipe = payload.recipe or {}
    if not recipe:
        raise HttpError(400, 'There is no recipe to record.')
    if not _verified_ok(recipe):
        raise HttpError(
            400, 'varic only records a setup it has seen work. This one did not finish.'
        )

    row, _ = ProjectSetupRecipe.objects.get_or_create(project=project)
    verified = recipe.get('verified') or {}
    is_owner = api.manages(project, request.user)

    if not is_owner:
        # Ownership alone. `get_or_create` above leaves `row.recipe == {}` on a project that
        # has never been captured, so `and row.recipe` let any ACTIVE workspace member's FIRST
        # capture through as canonical -- and `Project.access_q` is purely a workspace
        # question, so the reach is everyone in it.
        row.proposed_recipe = recipe
        row.proposed_by = request.user
        row.proposed_at = timezone.now()
        row.save(update_fields=['proposed_recipe', 'proposed_by', 'proposed_at', 'updated_at'])
        return _out(row)

    row.recipe = recipe
    row.schema_version = int(recipe.get('schema_version') or 1)
    row.verified_status = ProjectSetupRecipe.VerifiedStatus.OK
    row.verified_at = timezone.now()
    row.verified_commit = verified.get('commit') or ''
    row.verified_by = request.user
    row.verified_machine = verified.get('machine') or {}
    row.classifier_version = int(verified.get('classifier_version') or 1)
    row.save()
    return _out(row)


@router.post('/projects/{project_id}/setup-recipe/accept/')
def accept_proposal(request, project_id: int):
    """The owner blesses a teammate's proposal. Only the owner, and only if there is one."""
    project = api.get_owned_project_or_404(request, project_id)
    row = ProjectSetupRecipe.objects.filter(project=project).first()
    if row is None or row.proposed_recipe is None:
        raise HttpError(404, 'There is nothing proposed for this project.')
    proposed = row.proposed_recipe
    verified = (proposed or {}).get('verified') or {}
    row.recipe = proposed
    row.verified_by = row.proposed_by
    row.verified_at = row.proposed_at
    row.verified_status = ProjectSetupRecipe.VerifiedStatus.OK
    # The rest of the provenance moved with it. These kept the PREVIOUS recipe's values, so
    # an accepted proposal was served with somebody else's machine and commit attached to it.
    row.verified_machine = verified.get('machine') or {}
    row.verified_commit = verified.get('commit') or ''
    row.schema_version = int((proposed or {}).get('schema_version') or 1)
    row.classifier_version = int(verified.get('classifier_version') or 1)
    row.proposed_recipe = None
    row.proposed_by = None
    row.proposed_at = None
    row.save()
    return _out(row)


@router.post('/projects/{project_id}/setup-recipe/decline/')
def decline_proposal(request, project_id: int):
    """Keep mine. The proposal is dropped; nothing about the recorded recipe changes."""
    project = api.get_owned_project_or_404(request, project_id)
    row = ProjectSetupRecipe.objects.filter(project=project).first()
    if row is None or row.proposed_recipe is None:
        raise HttpError(404, 'There is nothing proposed for this project.')
    row.proposed_recipe = None
    row.proposed_by = None
    row.proposed_at = None
    row.save(update_fields=['proposed_recipe', 'proposed_by', 'proposed_at', 'updated_at'])
    return _out(row)


@router.post('/projects/{project_id}/setup-recipe/replay/')
def record_replay(request, project_id: int, payload: SetupReplayIn):
    """A teammate ran it. Field measurement, not the lab — `verified.replays` is the number
    that says whether this works for people who were not there when it was captured."""
    project = api.get_project_or_404(request, project_id)
    row = ProjectSetupRecipe.objects.filter(project=project).first()
    if row is None:
        raise HttpError(404, 'This project has no recorded setup.')
    entry = {
        'user': getattr(request.user, 'email', '') or '',
        'at': timezone.now().isoformat(),
        'result': payload.result or 'unknown',
        'first_failed_step': payload.first_failed_step or '',
    }
    row.replays = [*(row.replays or []), entry][-50:]
    row.save(update_fields=['replays', 'updated_at'])
    return _out(row)
