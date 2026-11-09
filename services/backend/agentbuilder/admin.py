"""Admin for the agent builder.

Wholly generated: these models had no admin.py at all, and none of them has a
curated view worth hand-writing yet. Add an explicit `@admin.register` class above
the `auto_register` call when one earns it — `auto_register` leaves it alone.
"""

from core.admin_auto import auto_register

auto_register('agentbuilder')
