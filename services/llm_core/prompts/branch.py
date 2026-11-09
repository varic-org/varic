"""Section 2a: the paragraph that tells the model WHICH tree it is reading.

Five note shapes and `branch_note`, which picks one. General chat gets none at all — its
prompt bytes are byte-identical to before this existed, and it is the ONLY scope that is
handed no sentence about which tree it read.

The fifth shape is `_CHECKOUT_UNNAMED_NOTE`, and it exists because the two states Claude
answers with `unavailable` (the stream row is gone; no work branch was ever stamped) reach
a vendor runtime as a checkout read with NO branch to name. Those runtimes read the user's
folder whatever we do, so the note cannot promise a refusal the way `_UNAVAILABLE_NOTE`
does — it says the same thing in the vocabulary they actually have: what you are reading
is not this stream, and you know nothing about this stream's code.
"""

from .ns import prompts

# The section that tells the model WHICH TREE it is reading. Five shapes; General chat
# gets none at all.
#
# Every word of the `ref` variant is doing work:
#   * naming the branch is what turns "that file does not exist" into "I don't see it on
#     `runner/stream-19`" — the difference between the reported bug and a correct answer;
#   * the uncommitted-work caveat is the real, permanent cost of not checking out, and a
#     model that does not know it will re-invent the same false absence claim;
#   * the incident is quoted because an abstract rule ("be careful about branches") did not
#     stop it. A dated, concrete failure is what a model actually pattern-matches against.

_STREAM_TREE_HEADER = '## Which code you are reading — say this, never guess\n'

_REF_NOTE = """{header}
You are reading the branch `{branch}` — this workstream's own work branch — straight from git \
history. The file tree below, and every `read_file` and `grep_code` result you get, come \
from that branch and NOT from the user's working folder, which may be sitting on any other \
branch.

Two consequences, both of which you must respect:

* **Uncommitted edits are invisible to you.** The branch is read from committed history \
without checking it out, so a file the user saved a minute ago and has not committed is not \
there — and its absence is not evidence.
* **Never tell the user a file "does not exist".** Say what is actually true: you do not see \
it on `{branch}`. On 2026-08-15 a chat inside a workstream reported that the login code five \
tickets had just built was missing and that the app "still shows the original todo app". \
Every claim was true of `main` and false of the branch the user was asking about, and he \
spent his afternoon debugging working code.

If the user asks about `main`, another branch, or a comparison between them, say that you \
are reading `{branch}` only. Do not answer from memory, and do not present this branch's \
contents as another branch's.
"""

_BASE_NOTE = """{header}
This workstream has NO COMMITS YET, so you are reading its base branch `{branch}` — the code the \
stream starts from — straight from git history. Nothing this workstream is meant to build exists \
anywhere yet: not on `{branch}`, not on `{stream_branch}` (which does not exist), not \
anywhere. If you are asked to plan work, plan it against what is on `{branch}`.

Two consequences, both of which you must respect:

* **Uncommitted edits are invisible to you.** The branch is read from committed history \
without checking it out, so a file the user saved a minute ago and has not committed is not \
there — and its absence is not evidence.
* **Never tell the user a file "does not exist".** Say what is actually true: you do not see \
it on `{branch}`. On 2026-08-15 a chat inside a workstream reported that the login code five \
tickets had just built was missing and that the app "still shows the original todo app". \
Every claim was true of one branch and false of the branch the user was asking about, and he \
spent his afternoon debugging working code.

Never describe what you read here as this workstream's work — it is what the workstream started from. \
Once the workstream has built something, this same conversation will be reading \
`{stream_branch}` instead.
"""

_UNAVAILABLE_NOTE = """{header}
This workstream's branch{branch} cannot be read: {detail}

Your file tools will REFUSE every call for this reason. You therefore know nothing about \
this workstream's code. Do not answer from the file tree, from the user's working folder, or \
from memory: say the branch is unavailable, repeat the reason above, and stop there.
"""

_CHECKOUT_NOTE = """{header}
You are reading the user's WORKING FOLDER, which is NOT this workstream's branch `{branch}`. \
{detail}

The folder may be checked out on any branch, so work this workstream has produced may be \
entirely absent from everything you read. Never report a file as missing on that basis — \
say that you are reading the working folder rather than `{branch}`, and that the two can \
differ.
"""


_CHECKOUT_UNNAMED_NOTE = """{header}
You are reading the user's WORKING FOLDER, and there is NO branch of this workstream's own that \
you can be pointed at. {detail}

Your file tools will still answer — from that folder — and everything they return describes \
whatever branch it happens to be checked out on, which has nothing to do with this workstream.

* **You know nothing about this workstream's own code.** Never present what you read as this \
stream's work, and never claim this workstream's work is present, absent, finished or broken.
* **Never tell the user a file "does not exist".** Say what is actually true: you are \
reading the working folder rather than this workstream, and the two can differ completely.

Say the reason above out loud before you say anything about the code.
"""


def branch_note(scope) -> str:
    """The 'which tree' section for this scope, or '' for General chat.

    ONLY General chat (no scope at all) gets ''. An empty branch NAME used to short-
    circuit here too, which silently dropped the disclosure in the one state that needs
    it loudest: a workstream whose row has vanished resolves to UNAVAILABLE with no branch
    name, and the model was then told nothing about which tree it was reading — the
    exact confidently-wrong answer R149 exists to prevent (found by the review-sweep
    over PR #451). A missing name is a reason to say "this workstream's branch", not a
    reason to say nothing.

    THE SAME BUG, ONE STATE ALONG (D3/D1 parity audit, 2026-09-05). The short-circuit was
    only moved past UNAVAILABLE, so it still swallowed a NAMELESS CHECKOUT scope — which is
    what those very states resolve to on codex, the dialect that reads the
    user's working folder no matter what we do. The loudest state stayed silent on exactly
    the runtimes that cannot be trusted to be reading the right tree. The worktree branch
    now comes first and discriminates on the DETAIL: General chat has neither a branch nor
    a reason, and only General chat gets ''."""
    if scope is None:
        return ''
    if scope.state == scope.UNAVAILABLE:
        # The name is interpolated WITH its backticks, so a nameless branch reads
        # "This stream's branch cannot be read: …" rather than pointing at an empty one.
        named = f' `{scope.branch}`' if scope.branch else ''
        return prompts._UNAVAILABLE_NOTE.format(
            header=prompts._STREAM_TREE_HEADER, branch=named, detail=scope.detail
        )
    if scope.reads_worktree:
        # GENERAL CHAT IS THE ONE WITH NEITHER: no branch and no reason to disclose. Its
        # prompt bytes stay identical to before any of this existed, which is the promise
        # `_untouched` pins. Everything else that reads the checkout does so because a
        # vendor runtime cannot be pointed at a ref, and the reason IS the disclosure.
        if not scope.branch and not scope.detail:
            return ''
        if not scope.branch:
            # The nameless case — a stream whose row is gone, or which records no work
            # branch. It used to fall through the `not scope.branch` guard below and say
            # NOTHING, on the two dialects that read the user's checkout no matter what:
            # the same silence R149 closed for `unavailable`, one state along. A missing
            # name is a reason to describe the tree WITHOUT one, not a reason to say
            # nothing (chat_scope.read_scope).
            return prompts._CHECKOUT_UNNAMED_NOTE.format(
                header=prompts._STREAM_TREE_HEADER, detail=scope.detail
            )
        return prompts._CHECKOUT_NOTE.format(
            header=prompts._STREAM_TREE_HEADER, branch=scope.branch, detail=scope.detail
        )
    if not scope.branch:
        # Any other state without a name should not exist; refuse to describe a tree
        # this function cannot name rather than inventing one.
        return ''
    if scope.reads_base:
        return prompts._BASE_NOTE.format(
            header=prompts._STREAM_TREE_HEADER,
            branch=scope.branch,
            stream_branch=scope.stream_branch or 'the stream branch',
        )
    return prompts._REF_NOTE.format(header=prompts._STREAM_TREE_HEADER, branch=scope.branch)
