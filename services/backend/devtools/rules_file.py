"""A project's rules: one markdown file per project, outside any repo.

`<PROJECT_RULES_ROOT>/<project id>/rules.md`. The scan writes it, a person edits it, and every
turn that can change the project's files reads it into its instructions.
"""

import os
import shutil
from pathlib import Path

from django.conf import settings

LIMIT = 6000
NAME = 'rules.md'
TOO_LONG = '{n:,} of {limit:,} characters. Shorten it to save.'


def root() -> Path:
    """Read at call time, so `override_settings` can move it."""
    return Path(settings.PROJECT_RULES_ROOT)


def path(project_id: int) -> Path:
    return root() / str(int(project_id)) / NAME


def read(project_id: int) -> str:
    try:
        return path(project_id).read_text(encoding='utf-8')
    except FileNotFoundError:
        return ''


def too_long(text: str) -> str:
    """'' when `text` fits, else the sentence that says by how much."""
    return TOO_LONG.format(n=len(text), limit=LIMIT) if len(text) > LIMIT else ''


def write(project_id: int, text: str) -> None:
    """Replace the file whole: written beside it, then moved over it."""
    target = path(project_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix('.tmp')
    tmp.write_text(text.strip() + '\n' if text.strip() else '', encoding='utf-8')
    os.replace(tmp, target)


def remove(project_id: int) -> None:
    shutil.rmtree(root() / str(int(project_id)), ignore_errors=True)


def count(text: str) -> int:
    """A rule is a bullet line."""
    return sum(1 for line in text.splitlines() if line.lstrip().startswith(('- ', '* ')))


def block(project_id: int) -> str:
    """The instructions section a coding turn gets, or '' when there are no rules."""
    text = read(project_id).strip()
    return (
        f'## Project rules\nFollow these in every change to this project.\n{text}' if text else ''
    )
