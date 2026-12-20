"""Login, session, signup and email verification.

Moved verbatim out of devtools/api/__init__.py; re-exported from devtools.schemas.
"""

from ninja import Schema


class LoginRequest(Schema):
    email: str = ''
    password: str
    # Legacy key, kept only because desktop shells apply an update on the NEXT
    # launch — an installed build will keep POSTing whatever the user typed under
    # `username` for at least one session after this ships. It is read as an
    # address, not as a username: the backend resolves by email either way.
    username: str = ''


class UserOut(Schema):
    id: int
    username: str
    email: str
    is_staff: bool = False
    # Whether the address has been proved. Reported here because the only other way
    # to learn it was to RESEND the code, which reissues and clears the proof — a
    # read that destroys what it reads. Defaulted True so accounts that predate
    # verification (everyone made by hand in admin) are not nagged forever.
    email_verified: bool = True
    # CHAT_MODES_V1_PLAN §2 — WHAT THIS DEPLOYMENT'S CHAT LOOP CAN ACTUALLY HONOR.
    #
    # `ChatRequest` is a plain ninja Schema, so a build that predates a mode DROPS the field
    # instead of refusing it: the desktop forwards `{"mode": "plan"}`, this server ignores it,
    # an ordinary turn runs, and the chip stays lit over an answer that was never planned. A
    # desktop is OTA'd independently of the cloud it talks to, so "newer client, older server"
    # is the normal state of the world for a day or two after every release, not an edge case.
    #
    # Advertising here closes it from the only side that CAN close it: the peer says what it
    # supports and the caller refuses what is not on the list. An older deployment omits the
    # field entirely — which is the honest answer "I have never heard of chat modes" — and
    # the desktop refuses pre-stream rather than billing a turn that silently does nothing.
    #
    # `/me/` and not the project payload because a mode is a property of THIS DEPLOYMENT's
    # chat loop (the CHAT_MODES constant), not of a project; and because the desktop already
    # calls it, so nothing new appears in the request graph.
    chat_modes: list[str] = []
    # WHETHER THIS DEPLOYMENT MAY SET A PROJECT UP AT ALL — the setup cage's kill-switch,
    # advertised where the create form can read it.
    #
    # `/me/` and not `/setup/status/` because the create modal has no project id: the checkbox
    # it draws decides something about a project that does not exist yet, and a per-project
    # route cannot answer that. `web_harnesses.py` made `project_id` optional for exactly this
    # reason, with the reason written down — otherwise the create form grows its own hardcoded
    # copy, which is the second source of truth that keeps rotting elsewhere.
    #
    # DEFAULTED FALSE, unlike `chat_modes`. Absence here means a deployment that predates this
    # field, and the safe reading of "I have never heard of the setup cage" is "do not offer
    # it" — offering a capture a box cannot serve is the exact bug this closes.
    setup_cage: bool = False
    # False for accounts with no password (desktop local user), which get no change-password UI.
    has_usable_password: bool = True


class CloudSessionOut(Schema):
    connected: bool = False


class SignupRequest(Schema):
    email: str
    password: str
    invite_token: str | None = None
    # Names the workspace sign-up creates; ignored when an invite is redeemed.
    workspace_name: str | None = None


class SignupOut(Schema):
    id: int
    username: str
    email: str
    verification_required: bool = True
    # Whether the verification mail was ACCEPTED by the provider. False means the
    # account exists but nothing was sent — an unverified sending domain, or the
    # Resend sandbox sender which only delivers to the account owner. Surfaced
    # because the alternative is a user staring at "check your email" forever.
    email_sent: bool = False
    # ONLY populated when settings.EMAIL_VERIFICATION_BYPASS is on (dev). Lets a
    # developer finish signup with no mail provider instead of digging in a log.
    dev_code: str | None = None


class ChangePasswordRequest(Schema):
    current_password: str
    new_password: str


class VerifyEmailRequest(Schema):
    code: str | None = None
    token: str | None = None
