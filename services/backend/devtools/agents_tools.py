"""Which handler runs a call of one of Varic's own tools from an agent's turn
(`api/host_work.work_agent_tool`). Every handler is `(turn, name, args) -> str`."""

from __future__ import annotations

from agents_core.varic_tools import SOURCE_TOOLS
from llm_core import web as llm_web


def runner(name: str):
    from . import (
        agents_background,
        agents_github,
        agents_issues,
        agents_jobs,
        agents_memory,
        agents_pr_branch,
        agents_recall,
        agents_sources,
        agents_sources_call,
        agents_web,
        chat_channels,
    )
    from .extension import agent as extension_agent

    for channel in chat_channels.registry().values():
        if channel.tool and name.startswith(channel.tool_prefix):
            return channel.tool
    named = {
        'schedule_run': agents_jobs.tool,
        'run_in_background': agents_background.tool,
        'search_chats': agents_recall.tool,
        'github': agents_github.tool,
        agents_issues.CREATE: agents_issues.tool,
        agents_issues.OPEN: agents_issues.tool,
        agents_pr_branch.FETCH: agents_pr_branch.tool,
        agents_pr_branch.PUSH: agents_pr_branch.tool,
        extension_agent.TOOL: extension_agent.tool,
        **{n: agents_memory.tool for n in agents_memory.TOOLS},
        **{n: agents_sources_call.run for n in SOURCE_TOOLS},
        # `sources` (the list) is answered from the turn's brief, never dialled: after the doors.
        'sources': agents_sources.tool,
        **{n: agents_web.tool for n in llm_web.NAMES},
    }
    if name not in named:
        raise ValueError(f'{name} is not one of Varic’s tools.')
    return named[name]
