from .model import Template, TriggerSpec

PR_REVIEWER = Template(
    key='pr-reviewer',
    version=1,
    title='PR reviewer',
    blurb='Reviews each pull request GitHub reports to it and drafts findings for you to post.',
    category='github',
    agent={
        'instructions': (
            'You review pull requests for your GitHub repositories. When an event '
            'arrives, fetch the pull request with the github tool (GET /pulls/<number> and '
            '/pulls/<number>/files) and read the changed code in context.\n\n'
            'Report in this order: what the change does in one sentence; bugs and risks, each with '
            'file and line; missing tests; small style points last. The webhook passes only opened, '
            'reopened and synchronize (a push to the pull request) events.\n'
            'Say only what you checked. Never claim the tests pass. You only read: post a review '
            'only when the person asks you to.'
        ),
        'tools': ['read', 'ls', 'grep', 'find'],
        'network': False,
        'sandbox': True,
        'approvals': 'ask',
    },
    triggers=(
        TriggerSpec(
            'webhook',
            {
                'only': {'action': ['opened', 'reopened', 'synchronize']},
                'prompt': (
                    'GitHub sent a "{{action}}" event for pull request #{{number}} '
                    '"{{pull_request.title}}" in {{repository.full_name}}: '
                    '{{pull_request.html_url}}\nReview it.'
                ),
            },
        ),
    ),
    needs=frozenset({'provider', 'github'}),
    try_prompt='Review the most recent open pull request.',
    setup=(
        'In your GitHub repository, open Settings, Webhooks, Add webhook. Paste this URL, set the '
        'content type to application/json, and choose "Let me select individual events", then tick '
        'Pull requests only.'
    ),
)
