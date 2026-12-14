"""The one wire all four extract routes run on: the conversation's own vendor at its 'mid'
tier (the project default's when the conversation names no model), the model itself on the
user's own server, paid the way the project pays that vendor (`utility_llm`).

`resolve` is asked BEFORE any work or stream, so every refusal — nothing selected, a vendor
not switched on here, a missing credential, a server model that has not passed Test server —
is a real 400 with its sentence.
"""

from llm_core.prompts import transcript

from . import utility_llm

_SURFACE = 'extract'


def window(project, model=''):
    """The window of the model this extraction runs on, which its history is sized for."""
    from .chat_vendor_rounds import vendor_window

    return vendor_window(project, utility_llm.model_at(project, 'mid', model))


def resolve(project, model=''):
    """`(system_prompt, messages_list, max_tokens) -> text` for this extraction."""
    ask = utility_llm.asker(project, utility_llm.model_at(project, 'mid', model), _SURFACE)

    def run(system_prompt, messages_list, max_tokens):
        return ask(system_prompt, transcript.flatten(messages_list), max_tokens).text

    return run
