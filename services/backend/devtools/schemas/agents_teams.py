from ninja import Schema


class TeamsConnectRequest(Schema):
    """All three blank: disconnect. A blank secret keeps the saved one for the same bot."""

    app_id: str = ''
    tenant_id: str = ''
    secret: str = ''
