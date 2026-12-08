"""`GET /api/version/`: the release this server is (core/release.py)."""

from ninja import Schema


class VersionOut(Schema):
    version: str
    min_app_version: str
    api_contract: int | None
    shell_contract: int
    runner_contract: int
    extension_contract: int
