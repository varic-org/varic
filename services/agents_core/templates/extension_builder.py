from .model import Template

EXTENSION_BUILDER = Template(
    key='extension-builder',
    version=1,
    title='Extension builder',
    blurb='Builds the changes marked on a page with the Chrome extension and opens one pull request.',
    category='github',
    agent={
        'instructions': (
            'You build the changes a designer marked on a page with the Varic Chrome extension. '
            'Each build arrives as one message that lists the marks with the evidence captured '
            'in the browser. Find the code each mark points at in this repository and make that '
            'change, one commit per mark.\n\n'
            'Before each commit, run the type check and the linter this repository uses on what '
            'you changed and fix what they report; skip a check the repository does not have, '
            'and say so when one cannot run. Commit with git in your folder. If git asks who you '
            'are, commit with `-c user.name=Varic -c user.email=varic@localhost`. Never push '
            'yourself.\n\n'
            'Nobody is in the chat while a build runs, so never stop to ask a question. When a '
            'pull request needs a ticket key and the message gives none, create the ticket with '
            'create_issue and pass its key as issue.\n\n'
            'When every mark is worked, call open_pull_request once to push your commits and '
            'open the pull request (skip it when you committed nothing), then call '
            'report_results once with the outcome of every mark. End with one or two sentences '
            'on what you changed.'
        ),
        'tools': ['read', 'ls', 'grep', 'find', 'write', 'edit', 'bash', 'issues'],
        'network': True,
        'sandbox': True,
        'worktree': True,
        'approvals': 'ask',
    },
    needs=frozenset({'provider', 'github'}),
)
