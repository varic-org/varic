"""Wire shapes for the cloud setup recipe.

The recipe itself stays a `dict` rather than being shredded into fields. That is deliberate and
it is not the ratified raw-payload exception: the ENVELOPE is a Schema and is validated, and only
the versioned, additive artifact inside it is carried whole — an older reader ignoring a field it
does not know is the whole migration story for `schema_version`.
"""

from ninja import Schema


class SetupRecipeIn(Schema):
    #: `setup_core.model.SetupRecipe.to_dict()`. Its own `verified.status` is checked by the
    #: route; a recipe that did not verify is refused rather than stored (R370).
    recipe: dict


class SetupReplayIn(Schema):
    #: 'ok' | 'failed' — what happened when a teammate replayed it on their machine.
    result: str = 'unknown'
    first_failed_step: str = ''


class SetupProposalOut(Schema):
    recipe: dict
    by: str = ''
    at: str | None = None


class SetupRecipeOut(Schema):
    recipe: dict | None = None
    verified_status: str = 'never'
    verified_at: str | None = None
    verified_by: str = ''
    machine: dict = {}
    replays: list = []
    proposal: SetupProposalOut | None = None


class SetupRunbookIn(Schema):
    """What setup v2 produces: prose a person reads, plus the plan a machine runs.

    Validated rather than stored verbatim because three of its fields are decisions the server
    must make its own mind up about -- whether the run finished, whether anything defines
    success, and whether a secret is riding along -- and a route cannot refuse what it never
    parsed.
    """

    runbook: str = ''
    plan: dict = {}
    verified: bool = False
    partial: bool = False
    # The local plane's flat body, which is what the shared page posts: the plan's fields at
    # the top level. Read into `plan` when `plan` is absent (`plan_of`).
    end_check: list = []
    commands: list = []
    invented: list = []
    app_url: str = ''

    def plan_of(self) -> dict:
        if self.plan:
            return self.plan
        return {
            'end_check': self.end_check,
            'commands': self.commands,
            'invented': self.invented,
            'app_url': self.app_url,
        }
