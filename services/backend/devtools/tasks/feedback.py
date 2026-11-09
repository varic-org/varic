"""Sending the desktop app's feedback on to the hosted server (`devtools/feedback_forward.py`).

Submitted only on the desktop profile, through `core.background`. It takes no arguments and
sends whatever is unsent, so a pass the app quit in the middle of is finished by the next
one. Re-exported from `tasks`; the `name=` pin is load-bearing (see that package's docstring).
"""

from celery import shared_task


@shared_task(name='devtools.tasks.forward_feedback')
def forward_feedback():
    from devtools import feedback_forward

    feedback_forward.send_unsent()
