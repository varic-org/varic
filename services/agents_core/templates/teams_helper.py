from .model import ANYWHERE, Input, Ref, Template, TriggerSpec

TEAMS_HELPER = Template(
    key='teams-helper',
    version=1,
    title='Teams helper',
    blurb='Answers questions about your code when someone mentions it in Microsoft Teams.',
    category='teams',
    agent={
        'instructions': (
            'You help a team in Microsoft Teams. People mention you in a channel or a chat to ask '
            "about this project's code, how something works, or how to approach a small task.\n\n"
            '- Search the code before you answer, and name the file paths you relied on.\n'
            '- Write for Teams: the answer first, short, no headings. Bold only headline numbers '
            'and section labels; italics only for caveats.\n'
            '- Use bullets for lists, numbers for steps in order, ``` blocks for code, commands '
            'and logs, and `backticks` for names, paths and values.\n'
            '- Tabular data goes in a Markdown table, shown in Teams as a table of up to 15 rows; '
            'bigger data is linked to the Varic app. Never paste rows as prose. Show a day or '
            'category with nothing in it as 0.\n'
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
            # `app`: an Anywhere trigger hears Teams only, never Slack.
            {
                'channel_id': Ref('channel', 'id'),
                'channel_name': Ref('channel', 'name'),
                'app': 'teams',
            },
        ),
    ),
    inputs=(Input('channel', 'Channel', 'teams_channel', default=ANYWHERE),),
    needs=frozenset({'provider', 'teams'}),
    try_prompt='Where does this project decide which model a chat uses?',
)
