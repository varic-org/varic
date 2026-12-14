"""AI Chat reads the web: one turn's `web_search` / `web_fetch`, on every model the turn can
call tools on, with pages cut to that model's share of its window (`budget.page_chars`).
"""

from __future__ import annotations

from llm_core import budget

from . import chat_vendor_rounds, web_tools


def for_turn(project, model, vendor, workspace=None):
    """This turn's `llm_core.web.Web`. Project chat searches as its project; workspace chat as
    the workspace this computer works for."""
    window = (
        chat_vendor_rounds.vendor_window(project, model, workspace)
        if vendor
        else budget.window_for(model)
    )
    return web_tools.make(project, window=window)


def offer(turn_tools, web) -> list:
    """The turn's tools with the web's two added — once: Claude refuses a turn that names a
    tool twice ("Tool names must be unique")."""
    have = {tool['name'] for tool in turn_tools}
    return [*turn_tools, *(spec for spec in web.specs() if spec['name'] not in have)]
