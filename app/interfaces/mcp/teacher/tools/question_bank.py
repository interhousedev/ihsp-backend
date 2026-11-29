"""Teacher question bank tools: the routes of /v1/teacher/question-bank.

Each tool resolves the subject to its EMIS id and calls the same question bank use
case as the web route with the caller as actor, so ownership and visibility rules
are the ones of the staff app. Absent without the question bank service.
"""

from typing import Annotated, Any
from uuid import UUID

from app.interfaces.http.v1.teacher_ai.question_bank import (
    BankQuestionOut,
    QuestionBody,
)
from app.interfaces.mcp.call_log import LogSpec
from app.interfaces.mcp.constants import WRITE_LIMIT
from app.interfaces.mcp.guard import current_actor
from app.interfaces.mcp.idempotency import IdempotencyKey, once
from app.interfaces.mcp.toolkit import ToolKit
from app.modules.notebooks.domain.question_bank import (
    BankQuestion,
    Difficulty,
    Visibility,
)
from app.shared.base_error import NotFoundError
from app.shared.contracts.teacher_ai import QuestionItem

from pydantic import Field

READ = "question-bank:read"
WRITE = "question-bank:write"

SubjectId = Annotated[UUID, Field(description="A subject the teacher teaches.")]
QuestionId = Annotated[UUID, Field(description="Question id (list_bank_questions).")]
Topic = Annotated[str, Field(min_length=1, max_length=255)]
Text = Annotated[str, Field(min_length=1, max_length=2000)]
Options = Annotated[list[str], Field(max_length=10)]


def _view(row: BankQuestion) -> dict[str, Any]:
    return BankQuestionOut(
        id=row.id,
        topic=row.topic,
        question=row.question,
        answer=row.answer,
        options=list(row.options),
        explanation=row.explanation,
        difficulty=row.difficulty,
        origin=row.origin,
        visibility=row.visibility,
        created_at=row.created_at,
    ).model_dump(mode="json")


def _bank(kit: ToolKit) -> Any:  # noqa: ANN401 - QuestionBankService
    return kit.deps.question_bank


async def _emis_of(kit: ToolKit, subject_id: UUID) -> int:
    emis = await kit.deps.schedule.subject_emis_id(subject_id)
    if emis is None:
        raise NotFoundError(params={"subject_id": str(subject_id)})
    return emis


def register(kit: ToolKit) -> None:
    """Register the question bank tools when the service is wired."""
    if kit.deps.question_bank is None:
        return
    _register_read(kit)
    _register_create(kit)
    _register_edit(kit)


def _register_read(kit: ToolKit) -> None:
    @kit.tool(READ, log=LogSpec(keep=("subject_id",)))
    async def list_bank_topics(subject_id: SubjectId) -> dict[str, Any]:
        """Topics of the subject's bank with the number of questions you see."""
        counts = await _bank(kit).topics(
            current_actor(), await _emis_of(kit, subject_id)
        )
        return {"items": [{"topic": t, "count": n} for t, n in counts.items()]}

    @kit.tool(READ, log=LogSpec(keep=("subject_id",)))
    async def list_curriculum_topics(subject_id: SubjectId) -> dict[str, Any]:
        """The EMIS curriculum topics of the subject, in plan order."""
        names = await _bank(kit).curriculum_topics(
            current_actor(), await _emis_of(kit, subject_id)
        )
        return {"items": [{"topic": t, "grade": None} for t in names]}

    @kit.tool(READ, log=LogSpec(keep=("subject_id", "limit", "offset")))
    async def list_bank_questions(
        subject_id: SubjectId,
        topic: Annotated[str | None, Field(max_length=255)] = None,
        limit: Annotated[int, Field(ge=1, le=100)] = 20,
        offset: Annotated[int, Field(ge=0)] = 0,
    ) -> dict[str, Any]:
        """One page of the questions you see, optionally of one topic."""
        rows, total = await _bank(kit).list_questions(
            current_actor(),
            emis_subject_id=await _emis_of(kit, subject_id),
            topic=topic,
            limit=limit,
            offset=offset,
        )
        return {"items": [_view(r) for r in rows], "total": total}

    @kit.tool(
        READ,
        read_only=True,
        idempotent=False,
        log=LogSpec(keep=("subject_id", "count", "difficulty")),
    )
    async def draw_bank_questions(
        subject_id: SubjectId,
        topic: Topic,
        count: Annotated[int, Field(ge=1, le=100)],
        difficulty: Difficulty | None = None,
        seed: Annotated[int | None, Field(description="Same seed, same draw.")] = None,
    ) -> dict[str, Any]:
        """A random set of questions of a topic without repeats."""
        rows = await _bank(kit).draw(
            current_actor(),
            emis_subject_id=await _emis_of(kit, subject_id),
            topic=topic,
            count=count,
            difficulty=difficulty,
            seed=seed,
        )
        return {"items": [_view(r) for r in rows]}


def _register_create(kit: ToolKit) -> None:
    @kit.tool(
        WRITE,
        read_only=False,
        idempotent=False,
        limit=WRITE_LIMIT,
        log=LogSpec(keep=("subject_id", "difficulty", "visibility")),
    )
    async def create_bank_questions(
        subject_id: SubjectId,
        topic: Topic,
        questions: Annotated[list[QuestionBody], Field(min_length=1, max_length=100)],
        difficulty: Difficulty = "medium",
        visibility: Annotated[
            Visibility,
            Field(description="teacher: only you; subject: the subject's teachers."),
        ] = "teacher",
        idempotency_key: IdempotencyKey = None,
    ) -> dict[str, Any]:
        """Store questions in a topic; ones you already see are skipped."""
        actor = current_actor()

        async def create() -> dict[str, Any]:
            result = await _bank(kit).save_generated(
                actor,
                emis_subject_id=await _emis_of(kit, subject_id),
                topic=topic,
                questions=[
                    QuestionItem(q.question, q.answer, tuple(q.options), q.explanation)
                    for q in questions
                ],
                difficulty=difficulty,
                origin="teacher" if visibility == "subject" else "ai",
                visibility=visibility,
            )
            return {"saved": len(result.saved), "skipped": len(result.skipped)}

        return await once(
            kit,
            user_id=actor.user_id,
            tool="create_bank_questions",
            key=idempotency_key,
            arguments={
                "subject_id": str(subject_id),
                "topic": topic,
                "questions": [q.model_dump(mode="json") for q in questions],
                "difficulty": difficulty,
                "visibility": visibility,
            },
            create=create,
        )


def _register_edit(kit: ToolKit) -> None:
    @kit.tool(
        WRITE,
        read_only=False,
        idempotent=True,
        limit=WRITE_LIMIT,
        log=LogSpec(keep=("question_id", "difficulty")),
    )
    async def update_bank_question(
        question_id: QuestionId,
        question: Text,
        answer: Text,
        options: Options | None = None,
        explanation: Annotated[str | None, Field(max_length=2000)] = None,
        difficulty: Difficulty | None = None,
    ) -> dict[str, Any]:
        """Rewrite a question you own (an administrator may edit any)."""
        row = await _bank(kit).edit(
            current_actor(),
            question_id,
            question=question,
            answer=answer,
            options=options or [],
            explanation=explanation,
            difficulty=difficulty,
        )
        return _view(row)

    @kit.tool(
        WRITE,
        read_only=False,
        idempotent=True,
        limit=WRITE_LIMIT,
        log=LogSpec(keep=("question_id", "visibility")),
    )
    async def set_bank_question_visibility(
        question_id: QuestionId,
        visibility: Annotated[
            Visibility,
            Field(description="teacher: only you; subject: the subject's teachers."),
        ],
    ) -> dict[str, Any]:
        """Share a question you own with the subject's teachers, or take it back."""
        await _bank(kit).set_visibility(current_actor(), question_id, visibility)
        return {"id": str(question_id), "visibility": visibility}

    @kit.tool(
        WRITE,
        read_only=False,
        destructive=True,
        idempotent=True,
        limit=WRITE_LIMIT,
        log=LogSpec(keep=("question_id",)),
    )
    async def delete_bank_question(question_id: QuestionId) -> dict[str, Any]:
        """Remove a question you own (an administrator may remove any)."""
        await _bank(kit).delete(current_actor(), question_id)
        return {"id": str(question_id), "deleted": True}
