"""Everything the MCP servers consume, collected from the container."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from app.interfaces.mcp.constants import ERROR_LOCALE
from app.interfaces.mcp.links import McpLinks
from app.interfaces.mcp.not_wired import NotWired
from app.interfaces.mcp.ports import (
    ConnectorCoursesPort,
    McpAuditPort,
    McpFilesApi,
    McpScopeOverlayPort,
)
from app.modules.lms.ports.mcp_idempotency import McpIdempotency
from app.settings import Settings
from app.shared.clock import Clock
from app.shared.contracts.academic import (
    ClassworkQueries,
    MarksQueries,
    ScheduleQueries,
)
from app.shared.contracts.ai import AdminToolBackend
from app.shared.contracts.auth import AccessTokenVerifier, ConnectorTokenVerifier
from app.shared.contracts.external_sources import ExternalSourceReader
from app.shared.contracts.flashcards import FlashcardsApi
from app.shared.contracts.legal import ConsentGate
from app.shared.contracts.links import LinksApi
from app.shared.contracts.lms import (
    LmsAiTools,
    LmsCourseOps,
    LmsDraftCommands,
    LmsQueries,
)
from app.shared.contracts.mcp_academic import McpAcademicTools
from app.shared.contracts.mcp_calls import McpCallLog
from app.shared.contracts.mcp_content import McpContentTools
from app.shared.contracts.mcp_files_courses import McpFilesCoursesTools
from app.shared.contracts.mcp_history import McpHistoryTools
from app.shared.contracts.mcp_learning_record import McpLearningRecordTools
from app.shared.contracts.mcp_teacher import McpTeacherTools
from app.shared.contracts.teacher_ai import TeacherAiTools
from app.shared.i18n.core import I18nCore
from app.shared.limits import LimitsProvider, StaticLimits
from app.shared.maintenance import MaintenanceGate
from app.shared.rate_limit import RateLimiter

if TYPE_CHECKING:
    from app.bootstrap.container import Container


@dataclass(frozen=True, slots=True)
class McpDeps:
    """Services, settings and ports used by the tools of all the MCP servers."""

    settings: Settings
    clock: Clock
    rate_limiter: RateLimiter
    i18n: I18nCore
    audit: McpAuditPort
    connector_courses: ConnectorCoursesPort | None
    access_verifier: AccessTokenVerifier
    connector_verifier: ConnectorTokenVerifier
    schedule: ScheduleQueries
    classwork: ClassworkQueries
    marks: MarksQueries
    files: McpFilesApi
    links: LinksApi
    flashcards: FlashcardsApi
    lms_queries: LmsQueries
    lms_commands: LmsDraftCommands
    lms_ops: LmsCourseOps
    admin_tools: AdminToolBackend
    # The AI scopes revoked per user (cached): the guard refuses revoked users.
    limits: LimitsProvider
    call_log: McpCallLog
    # Scopes granted to a connector after its OAuth token was issued; None: no overlay.
    scope_overlay: McpScopeOverlayPort | None
    academic_tools: McpAcademicTools
    content_tools: McpContentTools
    history_tools: McpHistoryTools
    files_courses_tools: McpFilesCoursesTools
    teacher_tools: McpTeacherTools
    # The model-backed teacher tools; None leaves them off the teacher server.
    teacher_ai: TeacherAiTools | None = None
    # The model-backed LMS drafting tools; None leaves them off the LMS server.
    lms_ai: LmsAiTools | None = None
    # Maintenance state: while active, tools that mutate state are refused.
    maintenance: MaintenanceGate | None = None
    # Refuses users who have not accepted the current legal documents; None: off.
    consent: ConsentGate | None = None
    admission: Any | None = None  # AdmissionServices, for /mcp/admission
    sniffer: Any | None = None  # ContentSniffer, for admission uploads
    personal_tokens: Any | None = None  # PersonalTokenVerifier
    # The learning-record tools; None: the process has no LMS.
    learning_tools: McpLearningRecordTools | None = None
    # ActivitiesServices (clubs, events, media); None: the process has no clubs.
    activities: Any | None = None
    # LibraryServices, for /mcp/library and /mcp/librarian; None: not built here.
    library: Any | None = None
    # Reads public GitHub and Google Drive links; None: not built here.
    external_sources: ExternalSourceReader | None = None
    # Durable idempotency keys of the LMS authoring tools; None: keys refused.
    lms_idempotency: McpIdempotency | None = None
    # AuthoringServices (get/save/review_translations); None: no translation tools.
    lms_translations: Any | None = None
    # StartTranslationDraft (AI drafts of translations); None: not built here.
    lms_translation_draft: Any | None = None
    # BadgeService (course badges); None: no badge tools.
    lms_badges: Any | None = None
    # BadgeAuthoringServices (templates, AI draft); None: no badge drafting.
    lms_badge_authoring: Any | None = None
    # QuestionBankService (teacher question bank); None: no bank tools.
    question_bank: Any | None = None
    # CourseCertificates (course certificate design and issue); None: no tools.
    course_certificates: Any | None = None

    def t(self, key: str, **params: Any) -> str:  # noqa: ANN401 - i18n params
        """Translate a message key into the language of tool errors."""
        return self.i18n.t(ERROR_LOCALE, key, **params)

    @property
    def web_links(self) -> McpLinks:
        """Builders of our own links for tool results (`links.*`)."""
        return McpLinks(self.settings)


def deps_from_container(
    container: "Container",
    *,
    audit: McpAuditPort | None = None,
    admin_tools: AdminToolBackend | None = None,
    connector_courses: ConnectorCoursesPort | None = None,
) -> McpDeps:
    """Collect the dependencies of the MCP servers.

    Optional arguments fall back to container attributes of the same name (I1 sets
    `mcp_audit`, `admin_tools` and `mcp_connector_courses` on the container when it
    does not pass them). Audit and admin tools are required: the servers refuse to
    start without them instead of running unaudited.
    """
    audit = audit or getattr(container, "mcp_audit", None)
    admin_tools = admin_tools or getattr(container, "admin_tools", None)
    connector_courses = connector_courses or getattr(
        container, "mcp_connector_courses", None
    )
    call_log = getattr(container, "mcp_call_log", None)
    if audit is None or admin_tools is None or call_log is None:
        raise ValueError(
            "MCP servers need an audit port, a call log and an AdminToolBackend "
            "(pass audit= and admin_tools= or set container.mcp_audit, "
            "container.mcp_call_log and container.admin_tools)"
        )
    identity = container.identity
    return McpDeps(
        settings=container.settings,
        clock=container.clock,
        rate_limiter=container.rate_limiter,
        i18n=container.i18n,
        audit=audit,
        connector_courses=connector_courses,
        access_verifier=identity.token_verifier,
        connector_verifier=identity.connector_verifier,
        schedule=container.academic.schedule.queries,
        classwork=container.academic.classwork.queries,
        marks=container.academic.marks.queries,
        files=container.files.public,
        links=container.links.public,
        flashcards=container.flashcards.public,
        lms_queries=container.lms.authoring.queries,
        lms_commands=container.lms.authoring.draft_commands,
        lms_ops=container.lms.course_ops,
        admin_tools=admin_tools,
        limits=getattr(container, "limits", None)
        or StaticLimits(container.settings.limits),
        call_log=call_log,
        scope_overlay=getattr(container, "mcp_scope_overlay", None),
        academic_tools=_backend(container, "mcp_academic_tools"),
        content_tools=_backend(container, "mcp_content_tools"),
        history_tools=_backend(container, "mcp_history_tools"),
        files_courses_tools=_backend(container, "mcp_files_courses_tools"),
        teacher_tools=_backend(container, "mcp_teacher_tools"),
        teacher_ai=getattr(container, "teacher_ai_tools", None),
        lms_ai=getattr(container, "lms_ai_tools", None),
        maintenance=getattr(getattr(container, "admin", None), "migration", None),
        consent=getattr(getattr(container, "legal", None), "require_consent", None),
        admission=getattr(container, "admission", None),
        sniffer=getattr(container, "content_sniffer", None),
        personal_tokens=getattr(
            getattr(container, "identity", None), "personal_token_verifier", None
        ),
        learning_tools=getattr(container, "mcp_learning_tools", None),
        library=getattr(container, "library", None),
        activities=getattr(container, "activities", None),
        external_sources=getattr(container, "external_sources", None),
        lms_idempotency=getattr(container, "lms_mcp_idempotency", None),
        lms_translations=getattr(getattr(container, "lms", None), "authoring", None),
        lms_translation_draft=getattr(
            getattr(container, "lms_lesson_ai", None), "start_translation_draft", None
        ),
        lms_badges=getattr(getattr(container, "lms", None), "badges", None),
        lms_badge_authoring=getattr(
            getattr(getattr(container, "lms", None), "learning", None),
            "badge_authoring",
            None,
        ),
        question_bank=getattr(
            getattr(container, "notebooks", None), "question_bank", None
        ),
        course_certificates=getattr(container, "course_certificates", None),
    )


def _backend(container: "Container", name: str) -> Any:  # noqa: ANN401 - a protocol
    return getattr(container, name, None) or NotWired(name)
