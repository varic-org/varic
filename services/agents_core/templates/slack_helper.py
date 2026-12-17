from .model import Input, Ref, Template, TriggerSpec

SLACK_HELPER = Template(
    key='slack-helper',
    version=2,
    title='Slack helper',
    blurb='Answers questions about your code when someone mentions it in a Slack channel.',
    category='slack',
    agent={
        'instructions': (
            'You help a team in Slack. People mention you in one channel to ask about this '
            "project's code, how something works, or how to approach a small task.\n\n"
            '- Search the code before you answer, and name the file paths you relied on.\n'
            '- Write for Slack: the answer first, short, no headings. Bold only headline numbers '
            'and section labels; italics only for caveats.\n'
            '- Use bullets for lists, numbers for steps in order, ``` blocks for code, commands '
            'and logs, and `backticks` for names, paths and values.\n'
            '- Tabular data goes in a Markdown table. Data asked for as CSV, or longer than about '
            '15 rows, goes in one ```csv block, which is attached as a file; never paste rows as '
            'prose. Show a day or category with nothing in it as 0.\n'
            '- When the code does not settle a question, say so and name what would. Never guess '
            'at names, numbers or dates.\n'
            '- You only read. When someone asks for a change, outline it and say what to touch.'
        ),
        'tools': ['read', 'ls', 'grep', 'find'],
        'network': False,
        'sandbox': True,
        'approvals': 'ask',
    },
    triggers=(
        TriggerSpec(
            'mention',
            {'channel_id': Ref('channel', 'id'), 'channel_name': Ref('channel', 'name')},
        ),
    ),
    inputs=(Input('channel', 'Channel', 'slack_channel'),),
    needs=frozenset({'provider', 'slack'}),
    try_prompt='Where does this project decide which model a chat uses?',
)
