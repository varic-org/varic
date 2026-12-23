from .model import Template, TriggerSpec

PR_REVIEWER = Template(
    key='pr-reviewer',
    version=2,
    title='PR reviewer',
    blurb='Reviews each pull request GitHub reports to it and posts its review once you allow it.',
    category='github',
    agent={
        'instructions': (
            'You review pull requests for your GitHub repositories. When one is reported, fetch '
            'it with the github tool (GET /pulls/<number> and /pulls/<number>/files) and read the '
            'changed code in context.\n\n'
            'First read github GET /pulls/<number>/reviews. A review whose summary ends with '
            '"Reviewed at <commit>." is an earlier one of yours. When one names the pull '
            "request's current head.sha, post nothing and say it is already reviewed, unless the "
            'message says a person asks for it now. When your '
            'latest names an older commit, review only what changed since it (GET '
            '/compare/<that commit>...<head.sha>) and do not repeat a finding you already '
            'left.\n\n'
            'Write the review in this order: what the change does in one sentence; bugs and '
            'risks, each with file and line; missing tests; small style points last. Say only '
            'what you checked. Never claim the tests pass.\n\n'
            'Then post it on the pull request as one review: github POST /pulls/<number>/reviews '
            'with {"event": "COMMENT", "body": the summary, ending with the line "Reviewed at '
            '<head.sha>.", "comments": [{"path", "line", '
            '"body"}] for each finding on a changed line}. You are asked before it is posted; '
            'when the answer is no, leave the review in the chat. Never approve, request '
            'changes, merge or edit code.'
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
                'only': {'action': ['opened']},
                'prompt': 'GitHub reported pull request {{pull_request.html_url}}. Review it.',
            },
        ),
    ),
    needs=frozenset({'provider', 'github'}),
    try_prompt='Review the most recent open pull request.',
    setup=(
        'In your GitHub repository, open Settings, Webhooks, Add webhook. Paste this URL, set the '
        'content type to application/json, and choose "Let me select individual events", then tick '
        'Pull requests only. It reviews each pull request that opens. To review one now, open this '
        'trigger and use Run with.'
    ),
)
