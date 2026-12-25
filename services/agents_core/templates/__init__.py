from .extension_builder import EXTENSION_BUILDER
from .model import (
    ANYWHERE,
    CHANNELS,
    Input,
    Made,
    Need,
    Ref,
    SlackChannel,
    Template,
    TriggerSpec,
    materialize,
    parse_inputs,
)
from .pr_reviewer import PR_REVIEWER
from .release_notes import RELEASE_NOTES
from .slack_helper import SLACK_HELPER
from .teams_helper import TEAMS_HELPER

TEMPLATES: dict[str, Template] = {
    t.key: t for t in (SLACK_HELPER, TEAMS_HELPER, RELEASE_NOTES, PR_REVIEWER)
}

__all__ = [
    'ANYWHERE',
    'CHANNELS',
    'EXTENSION_BUILDER',
    'TEMPLATES',
    'Input',
    'Made',
    'Need',
    'Ref',
    'SlackChannel',
    'Template',
    'TriggerSpec',
    'materialize',
    'parse_inputs',
]
