"""WHICH TREE a chat turn reads — the stream's branch, or the user's working checkout.

THE BUG THIS EXISTS FOR. Five tickets built a Firebase login onto `runner/stream-19`. Asked
inside that stream's own conversation why login failed, chat answered: "`src/firebase.ts`
does not exist (no Firebase initialization)", "`src/App.tsx` still shows the original todo
app", and asked the user to list `src/`. Every claim was TRUE OF `main` AND FALSE OF THE
BRANCH HE WAS ASKING ABOUT. `chat.py` rooted the tools at `project.repo_path` — the working
checkout, on whatever branch it happens to sit — and nothing told chat that a stream builds
somewhere else. So the moment a stream produces work, chat in that stream reports its
absence as fact and sends the user to debug working code.

THE RULE: a stream's chat reads THE STREAM'S BRANCH. Not "prefers"; reads. And it reads it
WITHOUT CHECKING OUT — `git show <ref>:<path>`, `git grep <pattern> <ref>` and
`git ls-tree -r <ref>` all read straight out of the object store, so the user's working tree,
index, HEAD and open editor are untouched. That constraint is explicit, and it is also
the only version of this that is safe to run while somebody is typing in the same folder.

FIVE STATES, and the last three are the point:

  * `worktree` with no branch — General chat. Byte-identical to the behaviour that shipped
    before this module existed: the filesystem checkout, uncommitted edits included. Nothing
    here may change what a General chat sees.
  * `ref` — a stream chat on a runtime whose file tools we control, whose branch exists.
    read_file, grep_code AND the system prompt's file tree all come off the stream's branch.
  * `ref_base` — the SAME, reading the stream's BASE branch, because the stream has no commits
    of its own yet. This is not an edge case, it is the normal state at the moment that
    matters most: the flow is create a stream → chat in it → plan → extract tickets
    → build, and at plan time the branch does not exist. The first version of this module
    refused there, which would have left plan mode with no file tools at all and an ungrounded
    plan — while the plan gate asserts every file a plan cites exists. It is a SEPARATE state
    from `ref` and must stay one: the prompt has to be able to say "this is what the stream
    started from", not "this is the stream's work", and a single flattened state would lose
    exactly the distinction the disclosure depends on.
  * `worktree` WITH a branch — a stream chat on a vendor runtime (codex) that drives
    its own tool loop inside a subprocess and cannot be handed an in-process reader. It reads
    the checkout, exactly as today, and the system prompt SAYS SO. That is not a fix, it is a
    disclosure; the fix would be refusing the turn, which nobody asked for.
  * `unavailable` — nothing can be read (no repo on this machine, not a git repo, neither the
    branch nor its base resolves). Every tool REFUSES and says why.

`unavailable` is the state that carries the whole design. The tempting behaviour is to fall
back to THE WORKING TREE when a ref will not resolve — and that is precisely the reported bug,
wearing a fix, because the working tree is on whatever branch the user last touched. Reading
the stream's declared BASE is a different thing entirely: it is a named ref, chosen by the
stream, disclosed as the base and never as the stream's own work. Nothing in this module falls
back to the checkout, and `read_scope` in chat.py never manufactures a worktree scope out of a
failed branch resolution.

WHAT A REF READ CANNOT SEE: uncommitted edits. Reading a branch without checking it out means
reading committed history, so a file the user saved a minute ago and has not committed is not
there. That is a real limit and it is disclosed in the system prompt, because a model that does
not know it will report "the file is absent" for the second time in this module's history.

DIVISION OF LABOUR. This module is git plumbing and scope state — bytes in, bytes out, no
user-facing sentences about search results. The WORDING lives where it already lived:
`tools.read_file_outcome` / `tools.grep_code` own every marker and every FB-33-hardened
message, and `prompts` owns the tree and the system prompt. So there is one place that decides
how a missing file is described, whichever tree it was missing from.

WHERE THE CODE IS. This module is now the family's import surface: it re-exports every
name — the definitions AND the imports the original module bound — so no call site had to
change, and the implementation lives in flat siblings.

  - `refscope_git`   — the read-only verb allowlist, the flags, and the two git runners
  - `refscope_state` — `ReadScope` and the four constructors that pick one of the states
  - `refscope_read`  — path containment, `blob`/`read_text`, and the tree listings
  - `refscope_grep`  — the `git grep` engine

The siblings reach back through `refscope_ns.refscope`, never by value, for the reasons
that module's docstring records. Two names deliberately do not: `_GIT_TIMEOUT_S` (a default
argument, evaluated at import time) and `ReadScope` (four return annotations, same reason).
"""

# `os`, `subprocess`, `threading` and `time` are re-exported because the original module
# bound them: a sibling reads them through the view, and dropping them here would break
# any caller (or patch) that reaches one as `refscope.<name>`.
import os  # noqa: F401  (re-exported: the original module bound it)
import subprocess  # noqa: F401  (re-exported: the original module bound it)
import threading  # noqa: F401  (re-exported: the original module bound it)
import time  # noqa: F401  (re-exported: the original module bound it)

from .git import (  # noqa: F401  (re-exported: the original module bound them)
    _GIT_FLAGS,
    _GIT_TIMEOUT_S,
    _READ_ONLY_VERBS,
    _git_argv,
    _git_env,
    _git_read,
)
from .grep import (  # noqa: F401  (re-exported: the original module bound them)
    _GREP_DIALECTS,
    ENGINE_NAME,
    _grep_once,
    _parse_row,
    grep_collect,
)
from .read import (  # noqa: F401  (re-exported: the original module bound them)
    _MAX_BLOB_BYTES,
    _SNIFF_BYTES,
    _looks_binary,
    _show_bounded,
    blob,
    dir_exists,
    normalise_path,
    read_text,
    tree_paths,
)
from .state import (  # noqa: F401  (re-exported: the original module bound them)
    ReadScope,
    _resolve_branch,
    branch_scope,
    checkout_scope,
    unavailable_scope,
    worktree_scope,
)
