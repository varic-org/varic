"""The "needs you" round trip, backend half (plan §8.4, memo §2.5).

Two routes and no more: read the open questions for a build, answer one. There is no
free-text route and there will not be one — the designer has left the page, so a question
that cannot be answered from the packet's own artifacts is not asked at all (see
`extension_questions`).

The answer body IS a ninja Schema, unlike the build submit. That is not an inconsistency:
the submit stores an OPEN payload verbatim and must not drop fields it has never heard of,
while an answer is a CLOSED two-field command whose every field this backend acts on. The
raw-dict exception is for store-verbatim endpoints only.

Scoped exactly as the build poll is — `Project.access_q` plus the soft-delete guard — and
404, never 403, for a question in someone else's project. A 403 would confirm the id exists.
"""

from ninja.errors import HttpError

from .. import api
from ..extension import arc as extension_arc
from ..extension.auth import ExtensionTokenAuth
from ..models import ExtensionQuestion, Project
from ..schemas import ExtensionAnswerIn, ExtensionQuestionOut

router = api.router


def _questions_for(request, build_id: str):
    return ExtensionQuestion.objects.filter(
        Project.access_q(request.auth.user, 'build__project__'),
        build__project__deleted_at__isnull=True,
        build__build_id=build_id,
    ).distinct()


def _to_out(question) -> ExtensionQuestionOut:
    return ExtensionQuestionOut(
        question_id=question.question_id,
        entry_id=question.entry_id,
        route_id=question.route_id,
        text=question.text,
        options=question.options,
        status=question.status,
        on_no_answer=question.on_no_answer,
        undeliverable_reason=question.undeliverable_reason,
        amend_ticket_id=question.amend_ticket_id,
    )


@router.get(
    '/extension/builds/{build_id}/questions/',
    auth=ExtensionTokenAuth(),
    response=list[ExtensionQuestionOut],
)
def list_extension_questions(request, build_id: str):
    """Every question this build raised, answered ones included.

    Answered and UNDELIVERABLE rows are returned too, deliberately: a designer who is
    shown only the open ones cannot tell "you were never asked" from "there was nothing
    to ask", and the second one is a change that silently did not happen."""
    return [_to_out(q) for q in _questions_for(request, build_id).order_by('created_at', 'id')]


@router.post(
    '/extension/builds/{build_id}/questions/{question_id}/answer/',
    auth=ExtensionTokenAuth(),
    response=ExtensionQuestionOut,
)
def answer_extension_question(request, build_id: str, question_id: str, data: ExtensionAnswerIn):
    """One picture chosen. Mints a commit on the SAME branch, so the SAME PR is amended.

    Answering twice is a 409 rather than a second commit: `answer_question` refuses a
    question that is not OPEN, which makes a double-tapped notification harmless."""
    question = _questions_for(request, build_id).filter(question_id=question_id).first()
    if question is None:
        raise HttpError(404, 'No such question.')
    try:
        answered = extension_arc.answer_question(question, data.option_id, request.auth.user)
    except ValueError as exc:
        raise HttpError(409, str(exc))
    return _to_out(answered)
