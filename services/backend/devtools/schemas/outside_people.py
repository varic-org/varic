"""People who asked an agent from outside the app, as a workspace's admins list and link them."""

from ninja import Schema


class OutsidePersonMember(Schema):
    user_id: int
    name: str
    email: str


class OutsidePersonOut(Schema):
    id: int
    name: str
    via: str
    email: str
    vouched: bool
    member: OutsidePersonMember | None
    linked_how: str
    runs_30d: int
    last_seen: str


class OutsidePersonLink(Schema):
    user_id: int
