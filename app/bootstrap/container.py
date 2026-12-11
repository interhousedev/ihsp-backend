"""The container: infrastructure shared by every process, plus module services."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from app.settings import Settings
from app.shared.clock import Clock, SystemClock
from app.shared.contracts.ai import AdminToolBackend, LlmGateway
from app.shared.contracts.notify import TelegramSender
from app.shared.db.engine import make_engine, make_sessionmaker
from app.shared.i18n.core import I18nCore
from app.shared.limits import LimitsProvider
from app.shared.paths import LOCALES_DIR
from app.shared.rate_limit import RateLimiter
from app.shared.tasks import TaskKicker

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

if TYPE_CHECKING:
    from app.interfaces.mcp.ports import (
        ConnectorCoursesPort,
        McpAuditPort,
        McpScopeOverlayPort,
    )
    from app.modules.academic.wiring import AcademicModule
    from app.modules.activities.wiring import ActivitiesServices
    from app.modules.admin.wiring import AdminServices
    from app.modules.admission.wiring import AdmissionServices
    from app.modules.ai.wiring import AiServices
    from app.modules.certificates.application.course_certificates import (
        CourseCertificates,
    )
    from app.modules.certificates.wiring import CertificatesServices
    from app.modules.dashboard.wiring import DashboardServices
    from app.modules.faces.wiring import FacesServices
    from app.modules.feedback.wiring import FeedbackServices
    from app.modules.files.ports.content_sniffer import ContentSniffer
    from app.modules.files.wiring import FilesServices
    from app.modules.flashcards.wiring import FlashcardsServices
    from app.modules.identity.application.student_achievements import (
        StudentAchievements,
    )
    from app.modules.identity.application.student_card import StudentCardService
    from app.modules.identity.application.student_profile import StudentProfiles
    from app.modules.identity.wiring import IdentityModule
    from app.modules.knowledge.wiring import KnowledgeServices
    from app.modules.legal.wiring import LegalServices
    from app.modules.library.wiring import LibraryServices
    from app.modules.links.wiring import LinksServices
    from app.modules.lms.application.authoring.add_blocks_from_questions import (
        QuestionBlocks,
    )
    from app.modules.lms.ports.mcp_idempotency import McpIdempotency
    from app.modules.lms.wiring import LmsModule
    from app.modules.lms.wiring_lesson_ai import LessonAiServices
    from app.modules.mail.wiring import MailServices
    from app.modules.media.wiring import MediaServices
    from app.modules.notebooks.wiring import NotebooksServices
    from app.modules.notify.wiring import NotifyServices
    from app.modules.onboarding.wiring import OnboardingServices
    from app.modules.posts.wiring import PostsServices
    from app.modules.privacy.wiring import PrivacyServices
    from app.shared.contracts.external_sources import ExternalSourceReader
    from app.shared.contracts.lms import LmsAiTools
    from app.shared.contracts.mcp_academic import McpAcademicTools
    from app.shared.contracts.mcp_calls import McpCallLog
    from app.shared.contracts.mcp_content import McpContentTools
    from app.shared.contracts.mcp_files_courses import McpFilesCoursesTools
    from app.shared.contracts.mcp_history import McpHistoryTools
    from app.shared.contracts.mcp_learning_record import McpLearningRecordTools
    from app.shared.contracts.mcp_teacher import McpTeacherTools
    from app.shared.contracts.teacher_ai import TeacherAiTools

# A module the current process does not build stays None (tests set what they need).
NOT_BUILT: Any = None


@dataclass(slots=True)
class Container:
    """Everything a process needs: infrastructure plus the modules it builds."""

    settings: Settings
    clock: Clock
    redis: Redis
    engine: AsyncEngine
    sessionmaker: async_sessionmaker[AsyncSession]
    kicker: TaskKicker
    rate_limiter: RateLimiter
    i18n: I18nCore
    telegram: TelegramSender = NOT_BUILT
    # The limits in force (overrides, extensions, staff), set at build time.
    limits: LimitsProvider | None = None
    identity: "IdentityModule" = NOT_BUILT
    student_card: "StudentCardService" = NOT_BUILT
    academic: "AcademicModule" = NOT_BUILT
    files: "FilesServices" = NOT_BUILT
    links: "LinksServices" = NOT_BUILT
    notify: "NotifyServices" = NOT_BUILT
    admin: "AdminServices" = NOT_BUILT
    ai: "AiServices" = NOT_BUILT
    flashcards: "FlashcardsServices" = NOT_BUILT
    dashboard: "DashboardServices" = NOT_BUILT
    mail: "MailServices" = NOT_BUILT
    lms: "LmsModule" = NOT_BUILT
    notebooks: "NotebooksServices" = NOT_BUILT
    media: "MediaServices" = NOT_BUILT
    library: "LibraryServices" = NOT_BUILT
    admission: "AdmissionServices" = NOT_BUILT
    certificates: "CertificatesServices" = NOT_BUILT
    course_certificates: "CourseCertificates" = NOT_BUILT
    student_profiles: "StudentProfiles" = NOT_BUILT
    student_achievements: "StudentAchievements" = NOT_BUILT
    knowledge: "KnowledgeServices" = NOT_BUILT
    feedback: "FeedbackServices" = NOT_BUILT
    legal: "LegalServices" = NOT_BUILT
    faces: "FacesServices" = NOT_BUILT
    onboarding: "OnboardingServices" = NOT_BUILT
    privacy: "PrivacyServices" = NOT_BUILT
    activities: "ActivitiesServices" = NOT_BUILT
    posts: "PostsServices" = NOT_BUILT
    admin_tools: AdminToolBackend = NOT_BUILT
    llm: LlmGateway = NOT_BUILT
    mcp_audit: "McpAuditPort" = NOT_BUILT
    mcp_connector_courses: "ConnectorCoursesPort" = NOT_BUILT
    mcp_call_log: "McpCallLog" = NOT_BUILT
    mcp_scope_overlay: "McpScopeOverlayPort | None" = None
    content_sniffer: "ContentSniffer" = NOT_BUILT
    mcp_academic_tools: "McpAcademicTools" = NOT_BUILT
    mcp_teacher_tools: "McpTeacherTools" = NOT_BUILT
    teacher_ai_tools: "TeacherAiTools | None" = None
    mcp_content_tools: "McpContentTools" = NOT_BUILT
    mcp_history_tools: "McpHistoryTools" = NOT_BUILT
    mcp_learning_tools: "McpLearningRecordTools | None" = None
    mcp_files_courses_tools: "McpFilesCoursesTools" = NOT_BUILT
    lms_ai_tools: "LmsAiTools | None" = None
    lms_mcp_idempotency: "McpIdempotency | None" = None
    external_sources: "ExternalSourceReader | None" = None
    lms_lesson_ai: "LessonAiServices" = NOT_BUILT
    lms_authoring: "QuestionBlocks" = NOT_BUILT
    closers: list[Callable[[], Awaitable[None]]] = field(default_factory=list)

    async def close(self) -> None:
        """Close module clients (S3, EMIS, Telegram), Redis and the engine."""
        for closer in reversed(self.closers):
            await closer()
        await self.redis.aclose()
        await self.engine.dispose()


def build_infrastructure(settings: Settings, kicker: TaskKicker) -> Container:
    """Build the infrastructure part of the container (opens no connection)."""
    redis = Redis.from_url(settings.redis.url, decode_responses=True)
    engine = make_engine(settings.database.url, settings.database.pool_size)
    return Container(
        settings=settings,
        clock=SystemClock(),
        redis=redis,
        engine=engine,
        sessionmaker=make_sessionmaker(engine),
        kicker=kicker,
        rate_limiter=RateLimiter(redis),
        i18n=I18nCore(LOCALES_DIR).load(),
    )
