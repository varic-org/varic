"""`python -m runner.clear_worktrees`, run IN a project's folder: remove the worktrees its
runner left there (`attach.clear_project_worktrees`, which says exactly which).

The desktop app runs it once a deleted project's runner has stopped
(`apps/desktop/lib/backend/children.js`): a ticket killed mid-run leaves
`/tmp/varic-worktree*` on disk and registered in the user's repository, and with the
project gone no later run would ever clear it. `VARIC_TAG` must be the runner's own.
"""

from runner import main

if __name__ == '__main__':
    main._attach_mod.clear_project_worktrees()
