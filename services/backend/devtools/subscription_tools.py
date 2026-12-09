"""The tools a chat turn on the Claude subscription is given: the backend's own, by proxy.

Split from `subscription_llm.py`, which is where the turn is run and why this is all the CLI
gets. Imports nothing of the model layer.
"""

from __future__ import annotations

import logging

from django.db import connections

from . import chat_budget

log = logging.getLogger('varic.subscription_llm')


class ReaderTools:
    """This turn's tools as the harness mounts them: one proxy per definition, each body
    the backend's own executor. The shape of a `SourcesRuntime` that is NOT a read-only
    catalog (`llm_core.sources.catalog.offers_catalog` is False), so every tool is offered
    by its own name and schema, exactly as the vendor path offers it."""

    def __init__(self, definitions, execute, on_call, cap: int):
        self._definitions = list(definitions)
        self._execute = execute
        self._on_call = on_call
        self.call_cap = cap
        # Answers only: a call the source never answered is not counted (`chat_budget`).
        self.count = chat_budget.CallCount(cap)

    @property
    def calls(self) -> int:
        return self.count.counted

    def tools(self) -> list:
        return [
            {
                'name': d['name'],
                'description': d.get('description') or '',
                'input_schema': d.get('input_schema') or {'type': 'object', 'properties': {}},
            }
            for d in self._definitions
        ]

    def withdrawn(self, name: str) -> str:  # noqa: ARG002 -- one cap for every tool
        return self.count.summarise_text() if self.count.spent else ''

    def call(self, name: str, args: dict) -> tuple[str, bool]:
        """On one of the harness's worker threads: a Django connection opened here is this
        call's, and is closed with it."""
        self._on_call(name, args or {})
        try:
            text = str(self._execute(name, args or {}))
            self.count.add(text)
            return text, False
        except Exception:  # noqa: BLE001 -- a tool that broke is a sentence the model reads
            log.exception('chat tool %s failed', name)
            self.count.add('')
            return f'[error] {name} could not be run.', True
        finally:
            connections.close_all()
