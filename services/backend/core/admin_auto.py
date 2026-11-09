"""Register every model in an app with a usable, generated ModelAdmin.

Why generated rather than 31 hand-written classes: the admin had drifted from the
models (6 of 37 registered, `agentbuilder` with no admin.py at all, and soft delete
invisible on two models that have it). Hand-writing the backlog closes today's gap
and re-opens it with the next model — and 31 classes would push devtools/admin.py
at the 500-line ceiling. This derives the configuration from the field types, so a
new model is administrable the day it is added.

Hand-written admins still win: `auto_register` skips anything already registered,
so an explicit `@admin.register` in the app's admin.py is the override.
"""

from django.apps import apps
from django.contrib import admin
from django.db import models

# Rendering a 50k-character prompt or a blob of JSON in a changelist column makes the
# page unreadable and slow. These types stay out of list_display and search_fields.
_BULKY = (models.TextField, models.JSONField, models.BinaryField, models.FileField)

# A changelist column per field is unusable past a handful; take the first few, which
# for Django models are the identifying ones (declaration order).
_MAX_COLUMNS = 8

_SEARCHABLE = (models.CharField, models.SlugField, models.EmailField, models.URLField)


def _concrete_fields(model):
    """Local, concrete, non-m2m fields — the only ones a changelist can show."""
    return [
        f
        for f in model._meta.get_fields()
        if getattr(f, 'concrete', False) and not f.many_to_many and not f.one_to_many
    ]


def _list_display(model):
    columns = ['pk']
    for f in _concrete_fields(model):
        if len(columns) >= _MAX_COLUMNS:
            break
        if f.primary_key or isinstance(f, _BULKY):
            continue
        # A FK column costs one query per row unless it is in list_select_related,
        # which _build_admin sets for exactly these.
        columns.append(f.name)
    return tuple(columns)


def _list_filter(model):
    out = []
    for f in _concrete_fields(model):
        if f.primary_key:
            continue
        if getattr(f, 'choices', None) or isinstance(f, models.BooleanField):
            out.append(f.name)
        # Soft delete: the reason this module exists. Without a filter, a deleted row
        # is indistinguishable from a live one in the admin, while every API path
        # filters it out.
        elif f.name == 'deleted_at':
            out.append(f.name)
    return tuple(out)


def _search_fields(model):
    return tuple(
        f.name
        for f in _concrete_fields(model)
        if isinstance(f, _SEARCHABLE) and not getattr(f, 'choices', None)
    )


def _readonly_fields(model):
    return tuple(
        f.name
        for f in _concrete_fields(model)
        if getattr(f, 'auto_now', False) or getattr(f, 'auto_now_add', False)
    )


def _raw_id_fields(model):
    """FKs as an id box, not a <select>.

    A plain FK widget loads every row of the target table into one dropdown; on
    Project or User that is a page that never finishes rendering.
    """
    return tuple(f.name for f in _concrete_fields(model) if f.many_to_one)


def _ordering(model):
    names = {f.name for f in _concrete_fields(model)}
    for candidate in ('created_at', 'timestamp', 'pk'):
        if candidate in names or candidate == 'pk':
            return (f'-{candidate}',)
    return ('-pk',)


def _build_admin(model):
    fks = _raw_id_fields(model)
    attrs = {
        'list_display': _list_display(model),
        'list_filter': _list_filter(model),
        'search_fields': _search_fields(model),
        'readonly_fields': _readonly_fields(model),
        'raw_id_fields': fks,
        'list_select_related': fks,
        'ordering': _ordering(model),
        'show_full_result_count': False,  # the COUNT(*) is the slowest part of a big changelist
    }
    return type(f'{model.__name__}AutoAdmin', (admin.ModelAdmin,), attrs)


def auto_register(app_label, site=None, exclude=()):
    """Register every not-yet-registered model in `app_label`.

    Call at the END of an app's admin.py, so hand-written admins above it are already
    registered and are left alone.
    """
    site = site or admin.site
    excluded = {m.__name__ for m in exclude}
    registered = []
    for model in apps.get_app_config(app_label).get_models():
        if model in site._registry or model.__name__ in excluded:
            continue
        site.register(model, _build_admin(model))
        registered.append(model.__name__)
    return registered
