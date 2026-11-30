"""Wiring of the lesson AI: the step tutor, video checks and translation drafts."""

from dataclasses import dataclass

from app.modules.lms.application.authoring.suggest_video_checks import (
    SuggestVideoChecks,
)
from app.modules.lms.application.authoring.translations import (
    DraftTranslations,
    StartTranslationDraft,
)
from app.modules.lms.application.learning.ask_tutor import AskTutor
from app.modules.lms.application.learning.coach_model import LessonCoachModel
from app.modules.lms.application.learning.tutor_page import TutorPage
from app.modules.lms.infrastructure.authoring.uow import SqlAuthoringUnitOfWork
from app.modules.lms.infrastructure.block_variant_store import SqlBlockVariantStore
from app.modules.lms.infrastructure.redis_recent_jobs import RedisRecentJobs
from app.modules.lms.infrastructure.translation_store import (
    SqlContentTranslationStore,
)
from app.modules.lms.infrastructure.tutor_history import RedisTutorHistory
from app.modules.lms.ports.authoring.unit_of_work import AuthoringUnitOfWork
from app.modules.lms.ports.lesson_ai import LessonModel
from app.modules.lms.wiring_learning import LearningServices
from app.shared.wiring import ModuleDeps


@dataclass(slots=True)
class LessonAiServices:
    """`container.lms_lesson_ai`: built only in processes with the AI module."""

    ask_tutor: AskTutor
    suggest_video_checks: SuggestVideoChecks
    draft_translations: DraftTranslations
    start_translation_draft: StartTranslationDraft


def build_lesson_ai(
    deps: ModuleDeps, *, learning: LearningServices, model: LessonModel
) -> LessonAiServices:
    """Build the use cases; learning access reuses the source reader's gate."""

    def authoring_uow() -> AuthoringUnitOfWork:
        return SqlAuthoringUnitOfWork(
            deps.sessionmaker,
            deps.outbox_writer,
            deps.audit_writer,
            deps.outbox_committed_hook,
        )

    limits = deps.effective_limits
    reader = learning.source_reader
    learning.coach_reply.model = LessonCoachModel(model)
    translations = SqlContentTranslationStore(deps.sessionmaker)
    return LessonAiServices(
        ask_tutor=AskTutor(
            reader.uow_factory,
            reader.gate,
            model,
            RedisTutorHistory(deps.redis),
            limits,
            deps.rate_limiter,
            deps.clock,
            TutorPage(
                reader.uow_factory,
                learning.get_attempt,
                learning.code_drafts.store,
            ),
        ),
        suggest_video_checks=SuggestVideoChecks(
            authoring_uow, model, limits, deps.rate_limiter
        ),
        draft_translations=DraftTranslations(
            authoring_uow,
            translations,
            model,
            SqlBlockVariantStore(deps.sessionmaker),
        ),
        start_translation_draft=StartTranslationDraft(
            authoring_uow,
            translations,
            deps.kicker,
            limits,
            deps.rate_limiter,
            RedisRecentJobs(deps.redis),
        ),
    )
