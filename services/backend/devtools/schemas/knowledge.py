"""Knowledge base v1 -- per-project product intent.

Moved verbatim out of devtools/api/__init__.py; re-exported from devtools.schemas.
"""

from ninja import Schema


class KnowledgeOut(Schema):
    id: int
    text: str
    status: str
    position: int


class KnowledgeCreate(Schema):
    text: str


class KnowledgePatch(Schema):
    text: str | None = None
    status: str | None = None
    position: int | None = None


class KnowledgeReorder(Schema):
    ids: list[int]  # entry ids in the author's desired order


class KnowledgeLimitsOut(Schema):
    max_entries: int
    max_inject_chars: int
    text_max_chars: int
    used_entries: int
    used_chars: int  # length of the block as it would be injected RIGHT NOW
