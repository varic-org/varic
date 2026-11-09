"""A conversation as ONE prompt, for a harness that takes a single user message.

The Agent SDK's `query()` is driven by one prompt string; the vendor wires take a messages
list. `flatten` folds the second into the first the way the desktop's local chat always has
(`orchestrator.chat_prompt._build_prompt`): prior turns labelled `User:` / `Assistant:`,
the newest last, and a conversation that is one user message is just that message.
"""

LABELS = {'user': 'User', 'assistant': 'Assistant'}


def text_of(content) -> str:
    """A message's text. A plain string is itself; a block list is its text blocks, in
    order. Anything that is not text (an image, a document, a tool call) is not said."""
    if isinstance(content, str):
        return content
    parts = []
    for block in content or []:
        if isinstance(block, dict) and block.get('type') == 'text' and block.get('text'):
            parts.append(str(block['text']))
    return '\n\n'.join(parts)


def unsayable(messages) -> list:
    """The block types in `messages` that `flatten` would drop, de-duplicated in order: a
    caller refuses the turn by name instead of answering about a file the model never saw."""
    kinds = []
    for message in messages or []:
        content = message.get('content')
        for block in content if isinstance(content, list) else []:
            kind = block.get('type') if isinstance(block, dict) else type(block).__name__
            if kind != 'text' and kind not in kinds:
                kinds.append(kind)
    return kinds


def flatten(messages) -> str:
    """`[{role, content}]` as one prompt string."""
    said = [(m.get('role'), text_of(m.get('content'))) for m in messages or []]
    said = [(role, text) for role, text in said if text]
    if not said:
        return ''
    if len(said) == 1 and said[0][0] == 'user':
        return said[0][1]
    return '\n\n'.join(f'{LABELS.get(role, "User")}: {text}' for role, text in said)
