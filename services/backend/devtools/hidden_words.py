"""The words for a result that used a connection its reader may not use. A LEAF: it imports
nothing. `answer` must stay byte-identical to the screen's `hiddenSentence(names, 'answer')`
(apps/frontend/src/utils/connectionAccess.ts)."""

OUTCOME = 'Answer not shown to you'


def name_list(names) -> str:
    names = list(names)
    if len(names) <= 2:
        return ' and '.join(names)
    if len(names) == 3:
        return f'{names[0]}, {names[1]} and {names[2]}'
    return f'{names[0]}, {names[1]} and {len(names) - 2} more'


def answer(names) -> str:
    """An AI Chat answer copied out of a shared chat by someone who may not see it."""
    verb = 'are' if len(names) > 1 else 'is'
    return f"This answer used {name_list(names)}, which {verb} limited to chosen people, so it isn't shown to you."


def left_out(names) -> str:
    """A past answer the model is not given in this chat."""
    return f"(Left out: this answer used {name_list(names)}, which can't be used in this chat.)"


def not_saved(names) -> str:
    """A memory write refused after the chat used what not everyone talking to the agent may."""
    return (
        f'Not saved: this chat used {name_list(names)}, which only some of the people who talk '
        "to you may use, and your memory is read in every chat. Don't try again. If you were "
        "asked to remember something, say in one line that you couldn't keep it."
    )


def not_scheduled(names, noted=False) -> str:
    """A job, or a job's note, refused after the chat used what not everyone talking to the
    agent may."""
    did, what, asked = (('Not noted', "a job's notes are", 'note something for a job')
                        if noted else ('Not scheduled', "a job's prompt is", 'set up a job'))  # fmt: skip
    return (
        f'{did}: this chat used {name_list(names)}, which only some of the people who talk to '
        f"you may use, and {what} shown to everyone. Don't try again. If you were asked to "
        f"{asked}, say in one line that you couldn't."
    )
