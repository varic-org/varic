"""The workspace's issue tracker, off the request (`devtools/trackers.py`): an issue's title
the tracker did not answer with in time, and the pull request link said on the issue once.
Re-exported from `tasks`; the `name=` pin is load-bearing (see that package's docstring).
"""

from celery import shared_task


@shared_task(name='devtools.tasks.fetch_issue_title')
def fetch_issue_title(link_id):
    from devtools import trackers

    trackers.fetch_title(link_id)


@shared_task(name='devtools.tasks.issue_writeback')
def issue_writeback(session_id, pr_url):
    from devtools import trackers

    trackers.write_back(session_id, pr_url)
