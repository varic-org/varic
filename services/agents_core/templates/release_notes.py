from .model import Input, Ref, Template, TriggerSpec

SKILL = """---
name: release-notes
description: Write the weekly release notes from the pull requests merged since the last release.
---
1. Find the last release: github GET /releases/latest. When there is none, use the last 7 days.
2. List merged pull requests: github GET /pulls?state=closed&sort=updated&direction=desc&per_page=50.
   Keep those with merged_at after the last release.
3. Group them as Features, Fixes and Other. Drop dependency bumps and CI-only changes unless they
   change behavior for users.
4. Write one line per change in plain words for a user, not the pull request title. Link it as
   (#number).
5. Open with one sentence on the week's biggest change. Leave a section out when it is empty.
6. When nothing merged, say "No changes this week." and stop.
"""

RELEASE_NOTES = Template(
    key='release-notes',
    version=1,
    title='Release notes',
    blurb='Every Monday, writes release notes from the pull requests merged since the last release.',
    category='schedule',
    agent={
        'instructions': (
            'You write release notes for your GitHub repositories. Follow your '
            'release-notes skill. Report only what the pull requests show; never invent a '
            'change. You only read: do not post, merge or edit anything.'
        ),
        'tools': ['read', 'ls', 'grep', 'find'],
        'network': False,
        'sandbox': True,
        'approvals': 'ask',
    },
    triggers=(
        TriggerSpec(
            'schedule',
            {
                'days': ['mon'],
                'time': Ref('time'),
                'tz': Ref('tz'),
                'prompt': "Write this week's release notes.",
            },
        ),
    ),
    memory={'skills/release-notes/SKILL.md': SKILL},
    inputs=(Input('time', 'Time on Monday', 'time', '09:00'),),
    needs=frozenset({'provider', 'github'}),
    try_prompt='Write release notes for what merged in the last 7 days.',
)
