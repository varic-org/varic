"""The model setup runs on, picked per project in How to run (R732, amends R531).

There is no "project default" to pick: the picker always names a provider's model. Until the
first run that is `setup_models.default` -- the project's AI's middle tier -- shown, never
stored by a read; the run that starts stores it, and from then it is fixed. Whatever is shown
is run exactly, with no step up, and every gate judges it (`setup_models` reads it). It is
setup's alone: the project's coding AI (its harness) is untouched. It is kept on its own column,
so Forget leaves it, and a change while a run is live is refused -- in `done` (the session open,
idle) it is saved for the NEXT run and the open session keeps its model.

What a picker may offer is the server's answer, per plane: a box under Varic's proxy runs only
the vendors the proxy carries, and a server model only once it passed Test server. A vendor
whose credential is missing is listed but not `connected`, and the pick says what it lacks --
never a quiet fall back to another vendor.

A plain module, for `setup_store.py`'s reason: no ninja here.
"""

from __future__ import annotations

from llm_core.catalog import model_catalog_gen as _catalog
from setup_core import transcript as tx

from . import local_box, providers, setup_follow, setup_models
from .models import ProjectSetupRecipe

LIVE_REFUSED = "Can't change the model while setup is running. Stop it to switch."
UNKNOWN = 'Setup cannot run on that model here. Pick one from the list.'
GONE = setup_models.GONE
_MAX = ProjectSetupRecipe._meta.get_field('setup_model').max_length


def _rows(request, project) -> list:
    """The catalog the picker draws, as `GET /harnesses/` serves it, this project's server's
    tested models included."""
    from .api.harnesses import _CATALOG_SELECTABLE, _endpoint_models, _model_out

    rows = [_model_out(m) for m in _CATALOG_SELECTABLE] + _endpoint_models(request, project.id)
    return [r.model_dump() for r in rows]


def runnable(project) -> list:
    """The providers setup can run on where this project runs. The picker blocks the rest, so
    its gateway rows and "Use a model ID…" offer exactly what `save` takes."""
    here = local_box.runs_here(project)
    return [
        p['id']
        for p in providers.REGISTRY
        if not p['hidden'] and (here or setup_models.reaches_a_box(p['id']))
    ]


def options(request, project) -> tuple[list, list]:
    """`(rows this plane can run, providers whose credential is there)`."""
    from . import this_computer

    can = runnable(project)
    offered, ok = [], {}
    with this_computer.acting_for(project):
        for p in can:
            if not setup_models.is_server(p):
                ok[p] = not setup_models.runs_on(project, p, '')
        for row in _rows(request, project):
            provider = row['provider']
            if provider not in can:
                continue
            if setup_models.is_server(provider):
                if setup_models.runs_on(project, provider, row['id']):
                    continue
                ok[provider] = True
            offered.append(row)
    return offered, sorted(p for p, yes in ok.items() if yes)


def _takes(project, value: str, rows: list) -> bool:
    """A row of the list, or an id that names its vendor (a gateway's, a typed one) on a
    provider setup runs on here. Never an untested server's: only Test server lists those."""
    if value in {r['id'] for r in rows}:
        return True
    provider = _catalog.provider_for(value) or ''
    if '/' not in value or value.split() != [value] or len(value) > _MAX:
        return False
    return provider in runnable(project) and not setup_models.is_server(provider)


def block(request, project) -> dict:
    """The `setup_model` half of `/setup/status/`: `picked` is the model setup runs on, the
    default included; '' only when the project names no AI and nothing was picked."""
    from . import this_computer

    models, connected = options(request, project)
    chosen = setup_models.models_for(project)
    with this_computer.acting_for(project):
        lacks = setup_models.runs_on(project, chosen['provider'], chosen['model'])
    return {
        'picked': chosen['model'],
        'models': models,
        'connected': connected,
        'runnable': runnable(project),
        'missing': lacks if chosen['model'] else '',
    }


def missing(project) -> str:
    """What the stored pick lacks here, '' with none or nothing missing: the checklist's word.
    An unstored default is judged by the checks it always was."""
    from . import this_computer

    pick = setup_models.picked(project)
    if not pick:
        return ''
    with this_computer.acting_for(project):
        return setup_models.runs_on(project, setup_models.provider_of(project), pick)


def live(project) -> bool:
    """A run is working, waiting on an answer, or stopping: the model is not changed under it."""
    work = setup_follow.active_unit(project)
    if work is None:
        return False
    state = (work.live_status or {}).get('state') or work.phase
    return bool(work.cancel_requested) or state != tx.DONE


class Refused(Exception):
    def __init__(self, status: int, sentence: str):
        super().__init__(sentence)
        self.status = status


def _one_prefix(value: str) -> str:
    """`anthropic/anthropic/x` -> `anthropic/x`: the typed-id field adds its vendor's prefix
    itself, so an id pasted with one already would otherwise fail only when it runs."""
    head, _, rest = value.partition('/')
    while rest.startswith(head + '/'):
        rest = rest[len(head) + 1 :]
    return f'{head}/{rest}' if rest else value


def fix_default(project) -> None:
    """A run starts: with nothing picked, the model it runs on -- the default -- becomes the
    pick, so a later change to the project's AI does not move setup under it."""
    model = setup_models.default(project)['model']
    if model:
        ProjectSetupRecipe.objects.get_or_create(project=project)
        ProjectSetupRecipe.objects.filter(project=project, setup_model='').update(setup_model=model)


def save(request, project, value) -> dict:
    """Keep the pick; `next_run` when a session is open and keeps the model it started on.
    Never '': there is no "project default" to go back to."""
    if not isinstance(value, str) or not value:
        raise Refused(400, UNKNOWN)
    value = _one_prefix(value)
    if not _takes(project, value, options(request, project)[0]):
        raise Refused(400, UNKNOWN)
    if live(project):
        raise Refused(409, LIVE_REFUSED)
    row, _ = ProjectSetupRecipe.objects.get_or_create(project=project)
    row.setup_model = value
    row.save(update_fields=['setup_model', 'updated_at'])
    return {'setup_model': value, 'next_run': setup_follow.active_unit(project) is not None}
