"""The composition root: builds the container for one process.

Wiring rules: each process (`PLANS`) builds only the modules it serves and holds only
the credentials it needs; modules talk to each other through the contracts in
`app/shared/contracts`, never by importing another module's internals.
"""

import hashlib
import hmac
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal, cast
from uuid import UUID

from app import settings as settings_module
from app.bootstrap.adapters.activities import (
    ActivitiesAudit,
    ActivitiesCaptcha,
    ActivitiesContactRelay,
    ActivitiesNotifier,
    ActivitiesUsers,
    LmsCourseDirectory,
    per_call,
)
from app.bootstrap.adapters.activities_media import (
    BrokerMediaKicker,
    FilesMediaStore,
)
from app.bootstrap.adapters.admin_tools import AdminToolBackendAdapter
from app.bootstrap.adapters.admission import (
    AdmissionCourseSourcesAdapter,
    AdmissionLmsCourseLookupAdapter,
    AdmissionMembershipAdapter,
    AdmissionUniChatsAdapter,
    AdmissionWebSearchAdapter,
)
from app.bootstrap.adapters.admission_certificates import AdmissionCertificatesAdapter
from app.bootstrap.adapters.admission_crypto import EssayKeyShredder
from app.bootstrap.adapters.admission_prompt_studio import AiPromptStudioAdmin
from app.bootstrap.adapters.admission_staff import AdmissionStaffDirectoryAdapter
from app.bootstrap.adapters.certificate_students import CertificateStudentsAdapter
from app.bootstrap.adapters.composition.library_platform_search import (
    LibraryPlatformSearch,
)
from app.bootstrap.adapters.composition.shared_platform_search import (
    SharedPlatformSearch,
)
from app.bootstrap.adapters.emis_source import make_emis_source
from app.bootstrap.adapters.external_sources import HttpExternalSourceReader
from app.bootstrap.adapters.faces import (
    FacesDirectoryAdapter,
    FacesProfilePhotoAdapter,
    LazyExcuseStatus,
)
from app.bootstrap.adapters.feedback import FeedbackMailAdapter, FeedbackPeopleAdapter
from app.bootstrap.adapters.guest_knowledge import GuestKnowledgeAdapter
from app.bootstrap.adapters.lazy_proxy import LazyProxy
from app.bootstrap.adapters.library_academic import LibraryAcademicAdapter
from app.bootstrap.adapters.library_lessons import LibraryLessonsAdapter
from app.bootstrap.adapters.lms_ai_review import (
    GatewayAiReviewModel,
    GatewayAiReviewWeb,
)
from app.bootstrap.adapters.lms_lesson_ai import LessonModelAdapter
from app.bootstrap.adapters.mail_suspension import MailSuspensionAdapter
from app.bootstrap.adapters.mcp_academic import build_academic_tools
from app.bootstrap.adapters.mcp_content import build_content_tools
from app.bootstrap.adapters.mcp_files import (
    build_files_courses_tools,
    connector_active_check,
)
from app.bootstrap.adapters.mcp_history import build_history_tools
from app.bootstrap.adapters.mcp_learning import build_learning_tools
from app.bootstrap.adapters.mcp_lms_ai import LmsAi
from app.bootstrap.adapters.mcp_offers import build_scope_overlay
from app.bootstrap.adapters.mcp_ports import (
    ConnectorCoursesAdapter,
    McpAuditAdapter,
    McpCallLogAdapter,
)
from app.bootstrap.adapters.mcp_teacher import build_teacher_tools
from app.bootstrap.adapters.media import MediaFilesAdapter, MediaOwnerAccess
from app.bootstrap.adapters.notebook_terms import NotebookTermsAdapter
from app.bootstrap.adapters.onboarding import (
    OnboardingCertificatesAdapter,
    OnboardingFacesAdapter,
)
from app.bootstrap.adapters.personal_data import build_sources
from app.bootstrap.adapters.prompt_slots import prompt_slots
from app.bootstrap.adapters.school_knowledge import (
    KnowledgeGapAdapter,
    KnowledgeLookupAdapter,
)
from app.bootstrap.adapters.signature_sniffer import SignatureSniffer
from app.bootstrap.adapters.student_discovery import StudentDiscoveryAdapter
from app.bootstrap.adapters.student_profile import StudentProfileAdapter
from app.bootstrap.adapters.telegram import (
    make_default_bot_token,
    make_multi_bot_sender,
)
from app.bootstrap.adapters.term_resolver import TermResolverAdapter
from app.bootstrap.adapters.usage_resolver import UsageResolverAdapter
from app.bootstrap.container import Container, build_infrastructure
from app.modules.academic.infrastructure.classwork.submission_reader import (
    SqlSubmissionReader,
)
from app.modules.academic.infrastructure.curriculum_topics.refresher import (
    RefreshCurriculumTopics,
)
from app.modules.academic.wiring import (
    AcademicModule,
    build_assessments,
    build_classwork,
    build_day_blocks,
    build_emis_import,
    build_excuses,
    build_marks,
    build_schedule,
    build_teaching,
)
from app.modules.activities.infrastructure.catalog import SqlOpportunityCatalog
from app.modules.activities.infrastructure.media_processor import (
    PillowFfmpegMediaProcessor,
)
from app.modules.activities.infrastructure.repositories import media_sql as media_sql
from app.modules.activities.infrastructure.repositories import sql as activities_sql
from app.modules.activities.ports.bundle import Ports as ActivitiesPorts
from app.modules.activities.ports.gateways import MediaConfig
from app.modules.activities.wiring import build as build_activities
from app.modules.admin.domain.lyceum_logo import LogoNotFoundError
from app.modules.admin.infrastructure.limit_snapshot import load_limit_snapshot
from app.modules.admin.wiring import build as build_admin
from app.modules.admission.application.student_search import StudentSearchService
from app.modules.admission.infrastructure.ai.prompt_source import RegistryPrompts
from app.modules.admission.infrastructure.ai_gateway import GatewayStructuredAi
from app.modules.admission.infrastructure.essay_crypto import (
    AesGcmEssayCipher,
    essay_key_store,
)
from app.modules.admission.infrastructure.student_chunks_repository import (
    SqlChunkCollector,
    SqlChunkStore,
)
from app.modules.admission.infrastructure.voice_openrouter import make_voice
from app.modules.admission.ports.erasure import ADMISSION_NOTIFICATION_TYPES
from app.modules.admission.wiring import build as build_admission
from app.modules.ai.application.request_catalog import declared_requests
from app.modules.ai.infrastructure.access_guard import AccessGuardedLlmGateway
from app.modules.ai.infrastructure.gateway_factory import (
    RoutedLlmGateway,
    RoutedWebSearchGateway,
    make_embedding_gateway,
    make_exa_page_reader,
    make_llm_gateway,
    make_web_search_gateway,
)
from app.modules.ai.infrastructure.recording_gateways import (
    RecordingEmbeddings,
    RecordingLlmGateway,
    RecordingWebSearch,
    UsageRecorder,
)
from app.modules.ai.infrastructure.tracing_opt_out import CachedTracingOptOut
from app.modules.ai.infrastructure.tracing_runtime import TracingRuntime
from app.modules.ai.infrastructure.usage_store import SqlUsageStore
from app.modules.ai.wiring import build as build_ai
from app.modules.ai.wiring import build_connectors, build_prompts
from app.modules.certificates.wiring import build as build_certificates
from app.modules.dashboard.wiring import build as build_dashboard
from app.modules.faces.wiring import build as build_faces
from app.modules.feedback.wiring import build as build_feedback
from app.modules.files.ports.content_sniffer import ContentSniffer
from app.modules.files.wiring import build as build_files
from app.modules.flashcards.ports.share_resolver import ShareResolver
from app.modules.flashcards.wiring import build as build_flashcards
from app.modules.identity.application.register_ports import CredentialStore
from app.modules.identity.application.student_achievements import (
    StudentAchievements,
)
from app.modules.identity.application.student_card import (
    CardLogo,
    StudentCardService,
)
from app.modules.identity.application.student_profile import StudentProfiles
from app.modules.identity.infrastructure.audit_writer import write_audit_events
from app.modules.identity.infrastructure.hydra.factory import build_hydra_admin
from app.modules.identity.infrastructure.repositories.card_token_repository import (
    SqlStudentCardTokens,
)
from app.modules.identity.infrastructure.wallet import build_wallet
from app.modules.identity.ports.email_sender import EmailSender
from app.modules.identity.ports.hydra_gateway import HydraGateway
from app.modules.identity.wiring import build as build_identity
from app.modules.knowledge.wiring import build as build_knowledge
from app.modules.legal.infrastructure.purpose_consents import SqlPurposeConsents
from app.modules.legal.wiring import build as build_legal
from app.modules.library.wiring import build as build_library
from app.modules.links.wiring import build as build_links
from app.modules.lms.wiring import build as build_lms
from app.modules.lms.wiring_lesson_ai import build_lesson_ai
from app.modules.media.wiring import build as build_media
from app.modules.notebooks.application.export.render import DocumentExporter
from app.modules.notebooks.application.llm import NotebookLlm
from app.modules.notebooks.application.teaching.submissions import (
    SubmissionResolvingTeacherAi,
)
from app.modules.notebooks.infrastructure.web_fetcher import HttpWebFetcher
from app.modules.notebooks.infrastructure.youtube_transcript import (
    YouTubeTranscriptProvider,
)
from app.modules.notebooks.wiring import build as build_notebooks
from app.modules.notebooks.wiring_studio import LmsApplyPorts
from app.modules.notify.infrastructure.outbox_writer import (
    SqlNotificationOutbox,
    write_notifications,
)
from app.modules.notify.ports.push_sender import PushSender
from app.modules.notify.wiring import build as build_notify
from app.modules.onboarding.wiring import build as build_onboarding
from app.modules.posts.wiring import build as build_posts
from app.modules.privacy.wiring import build as build_privacy
from app.modules.vectors.wiring import build as build_vectors
from app.settings import Settings
from app.shared.actor import Role
from app.shared.clock import Clock, local_today
from app.shared.contracts.ai import AiQueries, LlmGateway
from app.shared.contracts.embeddings import EmbeddingIndex
from app.shared.contracts.files import FilesApi
from app.shared.contracts.notebooks import NotebooksQueries
from app.shared.contracts.notify import TelegramSender
from app.shared.contracts.privacy import ErasureGateway
from app.shared.features import Feature, is_enabled
from app.shared.limits import EffectiveLimits
from app.shared.rate_limit import RateLimiter
from app.shared.tasks import TaskKicker
from app.shared.wiring import ModuleDeps

import structlog
from redis.asyncio import Redis

log = structlog.get_logger(__name__)

ProcessName = Literal[
    "all", "identity", "api", "bot", "mail", "worker", "scheduler", "cli"
]


@dataclass(frozen=True, slots=True)
class ProcessPlan:
    """Which parts of the system a process builds."""

    emis: bool  # EMIS gateway, registration, Vault (identity-side secrets)
    in_process_emis_source: bool  # marks read EMIS through the local gateway
    files: bool
    mail: bool
    full: bool  # classwork, marks, flash cards, links, AI, notify, admin
    lms: bool
    # Holds the OpenRouter and Exa keys. False: the AI gateways are built without them
    # and fail only when called (the bot and one-off CLI commands such as create-user
    # build the AI module without the keys in their environment).
    ai_keys: bool = True


PLANS: dict[str, ProcessPlan] = {
    "all": ProcessPlan(True, True, True, True, True, True),
    "cli": ProcessPlan(True, True, True, True, True, True, ai_keys=False),
    # Files too: Administration sets profile photos (`/v1/admin/users/{id}/photo`).
    "identity": ProcessPlan(True, True, True, False, False, False),
    "api": ProcessPlan(False, False, True, True, True, True),
    "bot": ProcessPlan(False, False, True, True, True, False, ai_keys=False),
    "mail": ProcessPlan(False, False, True, True, False, False),
    # The worker destroys the Vault secret of deleted accounts.
    "worker": ProcessPlan(True, False, True, True, True, True),
    "scheduler": ProcessPlan(False, False, False, False, False, False),
}


@dataclass(frozen=True, slots=True)
class BuildOverrides:
    """Replacements for infrastructure that tests and local tools pass in."""

    clock: Clock | None = None
    redis: Redis | None = None
    hydra: HydraGateway | None = None
    credentials: CredentialStore | None = None
    email_sender: EmailSender | None = None
    telegram: TelegramSender | None = None
    llm: LlmGateway | None = None
    push: PushSender | None = None


def make_deps(container: Container) -> ModuleDeps:
    """The infrastructure every module's build() receives."""
    kicker = container.kicker

    async def kick_dispatch() -> None:
        await kicker.kick("notify.dispatch_due")

    async def roles_of(user_id: UUID) -> frozenset[Role]:
        user = await container.identity.directory.get_user(user_id)
        return user.roles if user is not None else frozenset()

    limits = EffectiveLimits(
        container.settings.limits,
        lambda: load_limit_snapshot(container.sessionmaker),
        today=lambda: local_today(container.clock),
        roles=roles_of,
    )
    container.limits = limits
    return ModuleDeps(
        settings=container.settings,
        clock=container.clock,
        redis=container.redis,
        sessionmaker=container.sessionmaker,
        kicker=kicker,
        rate_limiter=container.rate_limiter,
        i18n=container.i18n,
        outbox_writer=write_notifications,
        audit_writer=write_audit_events,
        outbox_committed_hook=kick_dispatch,
        limits=limits,
        notification_outbox=SqlNotificationOutbox(),
    )


class _Assembler:
    """Builds the modules of one container in dependency order."""

    def __init__(
        self, container: Container, plan: ProcessPlan, overrides: BuildOverrides
    ) -> None:
        self.container = container
        self.plan = plan
        self.overrides = overrides
        # Cycles (links ↔ flash cards, links ↔ AI, files ↔ links/AI) go through proxies.
        self.usage_links: LazyProxy[Any] = LazyProxy("links (files usage)")
        self.usage_ai: LazyProxy[Any] = LazyProxy("ai (files usage)")
        self.ai_proxy: LazyProxy[AiQueries] = LazyProxy("ai (links)")
        self.usage_notebooks: LazyProxy[Any] = LazyProxy("notebooks (files usage)")
        self.usage_excuses: LazyProxy[Any] = LazyProxy("excuses (files usage)")
        self.usage_homework: LazyProxy[Any] = LazyProxy("homework (files usage)")
        self.notebooks_proxy: LazyProxy[NotebooksQueries] = LazyProxy(
            "notebooks (links)"
        )
        # Identity stores profile photos in files, which needs the academic terms.
        self.files_proxy: LazyProxy[FilesApi] = LazyProxy("files (identity photos)")
        self.erasure_proxy: LazyProxy[ErasureGateway] = LazyProxy("privacy (identity)")
        self.llm: LlmGateway | None = overrides.llm
        # Every model call is counted in the usage ledger (the decorators in ai).
        self.raw_llm: LlmGateway | None = overrides.llm
        # Set by build_embeddings (after the AI module); the AI module reads it late.
        self.embedding_index: EmbeddingIndex | None = None
        self.knowledge_lookup: KnowledgeLookupAdapter | None = None
        self.knowledge_gaps: KnowledgeGapAdapter | None = None
        # Langfuse: the project Administration sets; the route service feeds it the
        # project and the per-pipeline switches. Flushed on shutdown.
        self.tracing = TracingRuntime()
        container.closers.append(self.tracing.close)
        self.recorder = UsageRecorder(
            SqlUsageStore(container.sessionmaker), container.clock, self.tracing
        )
        self.deps = make_deps(container)
        self.prompts = build_prompts(self.deps, prompt_slots(), declared_requests())
        # Built before privacy and admission: erasure shreds the essay data key.
        self.essay_key_store = essay_key_store(container.settings)
        self.essay_cipher = AesGcmEssayCipher(self.essay_key_store)

    def add_closer(self, closer: Callable[[], Awaitable[None]]) -> None:
        """Register something to close with the container."""
        self.container.closers.append(closer)

    def build(self) -> None:
        """Run every step the process needs."""
        self.build_telegram()
        self.container.legal = build_legal(self.deps)
        self.build_identity_and_schedule()
        if self.plan.files:
            self.build_files()
        if self.plan.full:
            self.build_core()
        if self.plan.mail:
            self.build_mail()
        if self.plan.full:
            self.build_notify_and_admin()
            self.build_ai()
        if self.plan.lms:
            self.build_lms()
        if self.plan.full:
            self.build_library()
            self.build_admission()
            self.build_activities()
            self.build_notebooks()
            self.build_media()
            self.build_mcp_ports()

    # - - - Steps - - -

    def build_telegram(self) -> None:
        """TelegramSender: real or fake by TELEGRAM__MODE."""
        if self.overrides.telegram is not None:
            self.container.telegram = self.overrides.telegram
            return
        sender, closers = make_multi_bot_sender(
            self.container.settings, self.container.redis, self.container.sessionmaker
        )
        self.container.telegram = sender
        for closer in closers:
            self.add_closer(closer)

    def build_identity_and_schedule(self) -> None:
        """Identity auth, the academic schedule, then EMIS (needs the enrollment)."""
        c = self.container
        hydra = self.overrides.hydra
        if hydra is None:
            admin = build_hydra_admin(c.settings)
            self.add_closer(admin.aclose)
            hydra = admin
        identity = build_identity(
            self.deps,
            files=self.files_proxy.view,
            erasure=self.erasure_proxy.view,
            hydra=hydra,
            telegram_sender=c.telegram,
            email_sender=self.overrides.email_sender,
            default_bot_token=make_default_bot_token(c.settings, c.sessionmaker).get,
        )
        c.identity = identity
        directory = identity.directory

        async def limits_tracing(user_id: UUID) -> bool:
            return (await directory.get_preferences(user_id)).limit_ai_tracing

        self.recorder.use_opt_out(CachedTracingOptOut(limits_tracing))
        schedule = build_schedule(
            self.deps,
            identity=identity.directory,
            identity_commands=identity.commands,
            files=self.files_proxy.view,
        )
        c.academic = AcademicModule(
            schedule=schedule,
            day_blocks=build_day_blocks(self.deps),
            curriculum_topics=RefreshCurriculumTopics(self.deps.sessionmaker),
        )
        if self.plan.emis:
            emis = identity.attach_emis(
                self.deps,
                academic_enrollment=schedule.enrollment,
                credentials=self.overrides.credentials,
                legal=c.legal.hooks,
                erasure=self.erasure_proxy.view,
            )
            self.add_closer(emis.close)

    def build_files(self) -> None:
        """Files; where files are used comes from links and AI (late bound)."""
        c = self.container
        schedule = c.academic.schedule
        usage = (
            UsageResolverAdapter(
                self.usage_links.view,
                self.usage_ai.view,
                self.usage_notebooks.view,
                self.usage_excuses.view,
                self.usage_homework.view,
            )
            if self.plan.full
            else None
        )
        files = build_files(
            self.deps,
            terms=TermResolverAdapter(schedule.current_term, schedule.list_terms),
            usage=usage,
            sniffer=self.make_sniffer(),
        )
        c.files = files
        self.files_proxy.bind(files.public)
        self.add_closer(files.close)
        self.build_privacy()

    def build_privacy(self) -> None:
        """Data export and account erasure; identity reaches it through a proxy."""
        c = self.container
        export_sources, erase_sources = build_sources(
            self.deps.sessionmaker, extra_erase=[EssayKeyShredder(self.essay_cipher)]
        )
        c.privacy = build_privacy(
            self.deps,
            accounts=c.identity.auth.account_control,
            storage=c.files.storage,
            export_sources=export_sources,
            erase_sources=erase_sources,
        )
        self.erasure_proxy.bind(c.privacy.erasure)

    def make_sniffer(self) -> ContentSniffer:
        """libmagic, or in development a signature look-up when it is missing."""
        try:
            from app.modules.files.infrastructure.sniffing.magic_sniffer import (
                MagicSniffer,
            )

            return MagicSniffer()
        except ImportError:
            if self.container.settings.env == "prod":
                raise
            log.warning("libmagic_missing", fallback="SignatureSniffer")
            return SignatureSniffer()

    def build_core(self) -> None:
        """Flash cards, links, classwork and marks (links ↔ flash cards ↔ AI cycles)."""
        c = self.container
        schedule = c.academic.schedule
        identity = c.identity
        flashcards_links: LazyProxy[ShareResolver] = LazyProxy("links (flash cards)")
        flashcards = build_flashcards(self.deps, links=flashcards_links.view)
        links = build_links(
            self.deps,
            files=c.files.public,
            schedule=schedule.queries,
            identity=identity.directory,
            ai=self.ai_proxy.view,
            flashcards=flashcards.public,
            notebooks=self.notebooks_proxy.view,
            lesson_index=schedule.queries,
        )
        flashcards_links.bind(links.public)
        self.usage_links.bind(links.public)
        c.flashcards = flashcards
        c.dashboard = build_dashboard(self.deps)
        c.links = links
        excuses = build_excuses(
            self.deps,
            identity=identity.directory,
            schedule=schedule.queries,
            files=c.files.public,
        )
        self.usage_excuses.bind(excuses.file_usage)
        classwork = build_classwork(
            self.deps,
            identity=identity.directory,
            schedule=schedule.queries,
            links=links.public,
            excuse_coverage=excuses.coverage,
            files=c.files.public,
        )
        self.usage_homework.bind(classwork.file_usage)
        source, closer = make_emis_source(
            c.settings,
            gateway=identity.emis_services.gateway if identity.emis_services else None,
            in_process=self.plan.in_process_emis_source,
            redis=c.redis,
            clock=c.clock,
        )
        if closer is not None:
            self.add_closer(closer)

        async def card_logo() -> CardLogo | None:
            try:
                logo, data = await c.admin.lyceum_logo.read()
            except LogoNotFoundError:
                return None
            return CardLogo(data, c.settings.urls.api.rstrip("/") + logo.url)

        c.student_card = StudentCardService(
            directory=identity.directory,
            facts=schedule.enrollment,
            emis=source,
            files=c.files.public,
            tokens=SqlStudentCardTokens(c.sessionmaker),
            wallet=build_wallet(
                c.settings.wallet, [c.settings.urls.sp, c.settings.urls.app]
            ),
            logo=card_logo,
            limiter=c.rate_limiter,
            clock=c.clock,
            org_name=c.settings.brand.org_name,
            share_origin=c.settings.urls.share,
        )
        c.certificates = build_certificates(
            self.deps,
            files=c.files.public,
            emis=source,
            directory=CertificateStudentsAdapter(schedule),
        )
        c.knowledge = build_knowledge(
            self.deps, embeddings=lambda: self.embedding_index
        )
        emis_import = build_emis_import(
            self.deps,
            schedule=schedule,
            emis=source,
            identity=identity.directory,
            identity_commands=identity.commands,
            links=links.public,
            files=c.files.public,
        )
        marks = build_marks(
            self.deps,
            emis=source,
            identity=identity.directory,
            schedule=schedule.queries,
            identity_commands=identity.commands,
            enrollment=schedule.enrollment,
            links=links.public,
            bell_sync=emis_import.sync_class_hours,
            timetable_sync=emis_import.sync_group_timetable,
            material_resync=emis_import.sync_group_timetable,
            sync_all_students=emis_import.sync_student_all,
            sync_jobs=emis_import.sync_jobs,
            certificates=AdmissionCertificatesAdapter(
                c.certificates.list_types, c.certificates.list_my_entries
            ),
        )
        c.academic = AcademicModule(
            schedule=schedule,
            classwork=classwork,
            marks=marks,
            emis_import=emis_import,
            assessments=build_assessments(
                self.deps, identity=identity.directory, schedule=schedule.queries
            ),
            teaching=build_teaching(
                self.deps,
                schedule=schedule.queries,
                identity=identity.directory,
                marks=marks.queries,
                classwork=classwork.queries,
            ),
            excuses=excuses,
            day_blocks=c.academic.day_blocks,
        )

    def build_mail(self) -> None:
        """Mail; sending suspension is read from the identity user record."""
        try:
            from app.modules.mail.wiring import build as build_mail
        except ImportError:
            log.warning("module_not_available", module="mail")
            return
        c = self.container
        suspension = MailSuspensionAdapter(c.identity.auth.uow_factory, c.clock)
        c.mail = build_mail(
            self.deps,
            identity=c.identity.directory,
            files=c.files.public,
            suspension=suspension,
        )

    def build_notify_and_admin(self) -> None:
        """Notifications (bot renderers registered) and broadcasts."""
        c = self.container
        schedule = c.academic.schedule.queries
        c.notify = build_notify(
            self.deps,
            identity=c.identity.directory,
            schedule=schedule,
            links=c.links.public,
            mail=c.mail.public if c.mail is not None else cast(Any, None),
            files=c.files.public,
            telegram=c.telegram,
            push=self.overrides.push,
        )
        for closer in c.notify.closers:
            self.add_closer(closer)
        self.register_bot_renderers()
        c.admin = build_admin(
            self.deps,
            identity=c.identity.directory,
            schedule=schedule,
            step_up=c.identity.auth.step_up.verify,
            storage=c.files.storage,
        )
        self.build_feedback()
        self.build_faces()
        self.build_onboarding()

    def build_faces(self) -> None:
        """Entrance face recognition; excuses are read from academic lazily."""
        c = self.container
        c.faces = build_faces(
            self.deps,
            files=c.files.public,
            directory=FacesDirectoryAdapter(
                c.identity.directory, c.academic.schedule.queries
            ),
            excuses=LazyExcuseStatus(lambda: c.academic.excuse_status),
            sniffer=self.make_sniffer(),
            profile_photos=FacesProfilePhotoAdapter(
                c.identity.directory,
                c.files.public,
                c.identity.auth.set_user_photo,
                c.identity.auth.remove_user_photo,
            ),
        )

    def build_onboarding(self) -> None:
        """The post-registration wizard reads faces and imports certificates."""
        c = self.container
        c.onboarding = build_onboarding(
            self.deps,
            faces=OnboardingFacesAdapter(c.faces.has_face),
            importer=OnboardingCertificatesAdapter(c.certificates.import_emis),
        )

    def build_admission(self) -> None:
        """Admission platform; LMS courses only where LMS is built."""
        c = self.container
        lms = c.lms.learning if self.plan.lms else None
        course_sources = AdmissionCourseSourcesAdapter(
            c.academic.marks.queries,
            lms.list_my_courses if lms else None,
            lms.list_catalog if lms else None,
            lms.enroll_in_course if lms else None,
        )
        certificate_roster = AdmissionCertificatesAdapter(
            c.certificates.list_types, c.certificates.list_my_entries
        )
        c.admission = build_admission(
            self.deps,
            membership=AdmissionMembershipAdapter(c.academic.schedule.queries),
            course_sources=course_sources,
            library_books=c.library.bridge.book_catalogue,
            purpose_consents=SqlPurposeConsents(self.deps.sessionmaker),
            staff_directory=AdmissionStaffDirectoryAdapter(c.identity.directory),
            certificates=certificate_roster,
            ai=GatewayStructuredAi(NotebookLlm(c.llm, c.settings)) if c.llm else None,
            llm=NotebookLlm(c.llm, c.settings) if c.llm else None,
            files=c.files.public,
            identity=c.identity.directory,
            prompts=RegistryPrompts(self.prompts.registry),
            web_search=(
                AdmissionWebSearchAdapter(c.ai.web_search) if c.ai is not None else None
            ),
            profile_of=c.settings.ai_profile,
            lms_courses=(
                AdmissionLmsCourseLookupAdapter(c.lms.authoring.workspace)
                if self.plan.lms
                else None
            ),
            voice=make_voice(c.settings, self.deps.effective_limits, self.recorder),
            student_search=StudentSearchService(
                SqlChunkStore(self.deps.sessionmaker),
                SqlChunkCollector(self.deps.sessionmaker, course_sources),
                lambda: self.embedding_index,
                self.deps.clock,
            ),
            erasers=[self._revoke_admission_tokens, self._erase_notifications],
            final_erasers=[self._forget_admission_acceptances],
            uni_chats=AdmissionUniChatsAdapter(c.ai) if c.ai is not None else None,
            uni_web=c.ai.web_search if c.ai is not None else None,
            uni_pages=(
                make_exa_page_reader(c.settings, c.redis, required=self.plan.ai_keys)
                if c.ai is not None
                else None
            ),
            cipher=self.essay_cipher,
            essay_keys=self.essay_key_store,
            studio_admin=AiPromptStudioAdmin(self.prompts.admin),
            embeddings=lambda: self.embedding_index,
            student_discovery=StudentDiscoveryAdapter(
                c.identity.privacy_directory,
                c.identity.directory,
                AdmissionMembershipAdapter(c.academic.schedule.queries),
                certificate_roster,
            ),
        )
        c.identity.profile_privacy.attach_interests_source(c.admission.interests_draft)
        if c.ai is not None:
            c.ai.bindings.uni_chat = c.admission.uni_chat
            c.ai.bindings.admission = c.admission.assistant

    async def _revoke_admission_tokens(self, user_id: UUID) -> None:
        """Revoke the user's admission-scoped personal tokens before the erase."""
        await self.container.identity.auth.revoke_admission_tokens.execute(user_id)

    async def _erase_notifications(self, user_id: UUID) -> None:
        """Delete the admission notifications of the user for good."""
        await self.container.notify.public.delete_for_user(
            user_id, ADMISSION_NOTIFICATION_TYPES
        )

    async def _forget_admission_acceptances(self, user_id: UUID) -> None:
        """Delete the user's admission document acceptances (re-consent needed)."""
        await self.container.legal.forget_scope.execute(user_id, "admission")

    def build_activities(self) -> None:
        """Clubs, events and the shared opportunity catalog."""
        c = self.container
        s = c.sessionmaker
        c.activities = build_activities(
            ActivitiesPorts(
                clubs=per_call(s, activities_sql.SqlClubRepository),
                members=per_call(s, activities_sql.SqlMembershipRepository),
                transfers=per_call(s, activities_sql.SqlTransferRepository),
                events=per_call(s, activities_sql.SqlEventRepository),
                ratings=per_call(s, activities_sql.SqlRatingRepository),
                announcements=per_call(s, activities_sql.SqlAnnouncementRepository),
                planner=per_call(s, activities_sql.SqlPlannerRepository),
                drafts=per_call(s, activities_sql.SqlDraftRepository),
                points=per_call(s, activities_sql.SqlPointsRepository),
                team=per_call(s, activities_sql.SqlTeamRepository),
                links=per_call(s, activities_sql.SqlCourseLinkRepository),
                notifier=ActivitiesNotifier(s),
                users=ActivitiesUsers(c.identity.directory, s),
                courses=LmsCourseDirectory(s),
                captcha=ActivitiesCaptcha(c.settings.activities),
                contact_relay=ActivitiesContactRelay(
                    c.identity.directory, c.telegram, c.i18n
                ),
                limiter=c.rate_limiter,
                audit=ActivitiesAudit(s),
                catalog=per_call(s, SqlOpportunityCatalog),
                clock=c.clock,
                secret=_activities_key(c.settings, "secret"),
                ip_salt=_activities_key(c.settings, "ip_salt"),
                albums=per_call(s, media_sql.SqlAlbumRepository),
                media=per_call(s, media_sql.SqlMediaRepository),
                media_store=FilesMediaStore(c.files.public),
                media_processor=PillowFfmpegMediaProcessor(),
                media_kicker=BrokerMediaKicker(c.kicker),
                media_config=MediaConfig(
                    photo_max_bytes=c.settings.activities.media_max_photo_bytes,
                    video_max_bytes=c.settings.activities.media_max_video_bytes,
                    quota_bytes=c.settings.activities.media_club_quota_bytes,
                ),
            )
        )

    def build_feedback(self) -> None:
        """Platform feedback; responses go out through notify and mail."""
        c = self.container
        c.feedback = build_feedback(
            self.deps,
            files=c.files.public,
            people=FeedbackPeopleAdapter(
                c.identity.directory, c.academic.schedule.queries
            ),
            mailer=FeedbackMailAdapter(c.mail.public) if c.mail is not None else None,
        )

    def register_bot_renderers(self) -> None:
        """The bot module formats lesson prompts, mail and security notices."""
        try:
            from app.interfaces.bot.renderers import register_bot_renderers
        except ImportError:
            log.warning("module_not_available", module="bot renderers")
            return
        register_bot_renderers(self.container.notify.renderers, self.container)

    def build_ai(self) -> None:
        """The assistants; their Administration tools go through one adapter."""
        c = self.container
        tools = AdminToolBackendAdapter(c)
        c.admin_tools = tools
        env_llm = self.overrides.llm or make_llm_gateway(
            c.settings, required=self.plan.ai_keys
        )
        env_search = make_web_search_gateway(
            c.settings, c.redis, required=self.plan.ai_keys
        )
        connectors = build_connectors(
            self.deps, llm=env_llm, search=env_search, tracing=self.tracing
        )
        # Administration can route a pipeline at runtime: calls go through the router
        # (a test's own gateway is used as it is).
        self.raw_llm = (
            env_llm
            if self.overrides.llm
            else RoutedLlmGateway(env_llm, connectors.routing)
        )
        # Revoked users are refused before the call; the ledger counts the refusal.
        guarded = AccessGuardedLlmGateway(self.raw_llm, self.deps.effective_limits)
        self.llm = RecordingLlmGateway(
            guarded, self.recorder, prompts=self.prompts.registry
        )
        c.llm = self.llm
        ai = build_ai(
            self.deps,
            llm=self.llm,
            requests=self.prompts.requests,
            sniffer=self.make_sniffer(),
            identity=c.identity.directory,
            schedule=c.academic.schedule.queries,
            classwork=c.academic.classwork.queries,
            marks=c.academic.marks.queries,
            files=c.files.public,
            flashcards=c.flashcards.public,
            admin_tools=tools,
            links=c.links.public,
            web_search=RecordingWebSearch(
                RoutedWebSearchGateway(env_search, connectors.routing),
                self.recorder,
            ),
            embeddings=lambda: self.embedding_index,
            free_usage=self.recorder,
        )
        ai.prompts = self.prompts
        ai.connectors = connectors
        ai.bindings.share_lookup = c.links.public
        self.knowledge_lookup = KnowledgeLookupAdapter(c.knowledge.public)
        self.knowledge_gaps = KnowledgeGapAdapter(c.notify.public)
        ai.bindings.knowledge = self.knowledge_lookup
        ai.bindings.knowledge_gaps = self.knowledge_gaps
        ai.bindings.answer_notifier = c.notify.public
        c.posts = build_posts(
            self.deps,
            llm=c.llm,
            knowledge=GuestKnowledgeAdapter(c.knowledge.public),
        )
        self.ai_proxy.bind(ai.public)
        self.usage_ai.bind(ai.public)
        c.ai = ai

    def build_lms(self) -> None:
        """LMS authoring and learning."""
        c = self.container
        c.lms = build_lms(
            self.deps,
            identity=c.identity.directory,
            files=c.files.public,
            h5p_store=c.files.storage,
            groups=c.academic.schedule.queries,
            students=c.academic.schedule.queries,
            runtime_store=c.files.storage,
        )
        from app.modules.lms.infrastructure.mcp_idempotency import SqlMcpIdempotency

        c.lms_mcp_idempotency = SqlMcpIdempotency(c.sessionmaker)
        # Here, not with the MCP ports: every process serving media links needs it.
        c.lms.learning.redeem_media_grant.bind_connector_check(
            connector_active_check(c)
        )
        from app.modules.certificates.wiring_course import build_course_certificates
        from app.modules.lms.wiring_certificates import build_certificate_facts

        c.course_certificates = build_course_certificates(
            self.deps,
            facts=build_certificate_facts(
                self.deps,
                c.lms,
                identity=c.identity.directory,
                students=c.academic.schedule.queries,
            ),
            files=c.files.public,
            directory=c.identity.directory,
        )
        c.lms.learning.get_course_landing.bind_certificates(c.course_certificates)
        profile_reader = StudentProfileAdapter(c)
        c.student_profiles = StudentProfiles(
            identity=c.identity.directory,
            privacy=c.identity.privacy_directory,
            showcase=profile_reader,
            standing=profile_reader,
        )
        c.student_achievements = StudentAchievements(
            identity=c.identity.directory, source=profile_reader
        )
        github_token = c.settings.github.token
        drive_key = c.settings.google.drive_api_key
        c.external_sources = HttpExternalSourceReader(
            github_token=github_token.get_secret_value() if github_token else None,
            drive_api_key=drive_key.get_secret_value() if drive_key else None,
        )
        review = c.lms.learning.ai_review
        if review is not None and c.llm is not None:
            review.bind_model(
                GatewayAiReviewModel(llm=c.llm, settings=c.settings),
                GatewayAiReviewWeb(c.ai.web_search) if c.ai is not None else None,
            )
            review.bind_sources(c.external_sources)

    def build_library(self) -> None:
        """Library: books, materials and the UniLibrary base; before notebooks."""
        c = self.container
        c.library = build_library(
            self.deps,
            identity=c.identity.directory,
            files=c.files.public,
            academic=LibraryAcademicAdapter(c.academic.schedule, c.clock),
            lessons=LibraryLessonsAdapter(c.academic.schedule.queries, c.clock),
            embeddings=lambda: self.embedding_index,
        )
        c.ai.bindings.library_search = LibraryPlatformSearch(
            c.library.catalogue.list_items
        )

    def build_embeddings(self) -> EmbeddingIndex | None:
        """The vectors module's index; None when search by meaning is switched off."""
        settings = self.container.settings
        if not is_enabled(settings, Feature.VECTOR_SEARCH):
            return None
        raw = self.raw_llm or make_llm_gateway(settings)
        gateway = RecordingEmbeddings(
            make_embedding_gateway(settings, raw), self.recorder
        )
        self.embedding_index = build_vectors(self.deps, gateway=gateway).index
        return self.embedding_index

    def build_media(self) -> None:
        """Media jobs: voice-overs and videos pushed into the subject notebook."""
        c = self.container
        c.media = build_media(
            self.deps,
            files=MediaFilesAdapter(c.files.public),
            notebook_sink=c.notebooks.material_sink,
            access=MediaOwnerAccess(c.identity.directory, c.notebooks.teaching_scope),
            scope=c.notebooks.teaching_scope,
        )

    def build_notebooks(self) -> None:
        """Notebooks: built after AI and LMS; the assistant reaches it late-bound."""
        c = self.container
        llm = self.llm or self.overrides.llm or make_llm_gateway(c.settings)
        notebooks = build_notebooks(
            self.deps,
            llm=llm,
            identity=c.identity.directory,
            files=c.files.public,
            ai=c.ai.public,
            links=c.links.public,
            schedule=c.academic.schedule.queries,
            flashcards=c.flashcards.public,
            lms=c.lms.learning.source_reader if self.plan.lms else None,
            library=c.library.bridge.source_reader,
            library_queries=c.library.reader.queries,
            knowledge=self.knowledge_lookup,
            knowledge_gaps=self.knowledge_gaps,
            fetcher=HttpWebFetcher(),
            transcripts=YouTubeTranscriptProvider(),
            classwork=c.academic.classwork.queries,
            terms=NotebookTermsAdapter(c.academic.schedule.current_term),
            web_search=c.ai.web_search,
            workspace=c.lms.authoring.workspace if self.plan.lms else None,
            embeddings=self.build_embeddings(),
            requests=self.prompts.requests,
            lms_apply=(
                LmsApplyPorts(
                    workspace=c.lms.authoring.workspace_commands,
                    queries=c.lms.authoring.queries,
                    drafts=c.lms.authoring.draft_commands,
                )
                if self.plan.lms
                else None
            ),
        )
        c.ai.bindings.notebooks = notebooks.public
        c.ai.bindings.shared_search = SharedPlatformSearch(notebooks.shared_search)
        c.ai.bindings.notebooks_commands = notebooks.commands
        c.ai.bindings.documents = DocumentExporter()
        if self.plan.lms:  # the course author assistant (lms_author)
            authoring = c.lms.authoring
            c.ai.bindings.lms_workspace = authoring.workspace
            c.ai.bindings.lms_workspace_commands = authoring.workspace_commands
            c.ai.bindings.lms_queries = authoring.queries
            c.ai.bindings.lms_draft_commands = authoring.draft_commands
        self.usage_notebooks.bind(notebooks.public)
        self.notebooks_proxy.bind(notebooks.public)
        c.notebooks = notebooks

    def build_mcp_ports(self) -> None:
        """Ports the MCP servers need beyond the contracts."""
        c = self.container
        c.mcp_audit = McpAuditAdapter(c.sessionmaker)
        c.mcp_connector_courses = ConnectorCoursesAdapter(c.identity.auth.uow_factory)
        c.mcp_call_log = McpCallLogAdapter(c.sessionmaker)
        c.mcp_scope_overlay = build_scope_overlay(c)
        c.content_sniffer = self.make_sniffer()
        c.mcp_academic_tools = build_academic_tools(c)
        c.mcp_teacher_tools = build_teacher_tools(c)
        c.mcp_content_tools = build_content_tools(c)
        c.mcp_history_tools = build_history_tools(c)
        c.teacher_ai_tools = SubmissionResolvingTeacherAi(
            c.notebooks.teacher_ai,
            SqlSubmissionReader(c.sessionmaker, c.files.public),
        )
        # The bot is a full process without LMS and serves no MCP tools.
        if self.plan.lms:
            c.mcp_files_courses_tools = build_files_courses_tools(c)
            c.mcp_learning_tools = build_learning_tools(c)
            c.lms_ai_tools = LmsAi(llm=c.llm, settings=c.settings)
            c.lms.learning.badge_authoring.draft.model = LessonModelAdapter(
                c.llm, c.settings
            )
            c.lms_authoring = c.lms.authoring.question_blocks
            c.lms_lesson_ai = build_lesson_ai(
                self.deps,
                learning=c.lms.learning,
                model=LessonModelAdapter(c.llm, c.settings),
            )


async def build_container(
    settings: Settings,
    *,
    process: str,
    kicker: TaskKicker | None = None,
    overrides: BuildOverrides | None = None,
) -> Container:
    """Build the container for one process; modules the process does not need stay None.

    Without ``kicker`` tasks go to the taskiq broker, and the caller must have run
    ``await broker.startup()`` (the process bootstraps do).
    """
    plan = PLANS[process]
    if kicker is None:
        from app.interfaces.jobs.broker import TaskiqKicker, broker

        kicker = TaskiqKicker(broker)
    given = overrides or BuildOverrides()
    container = build_infrastructure(settings, kicker)
    if given.clock is not None:
        container.clock = given.clock
    if given.redis is not None:
        container.redis = given.redis
        container.rate_limiter = RateLimiter(given.redis)
    _Assembler(container, plan, given).build()
    log.info("container_built", process=process)
    return container


def _activities_key(settings: Any, field: str) -> str:
    """The configured activities key; a dev default is replaced by a derived one."""
    configured = getattr(settings.activities, field).get_secret_value()
    if configured != getattr(settings_module, f"DEV_ACTIVITIES_{field.upper()}"):
        return str(configured)
    service = settings.tokens.service_token.get_secret_value()
    return hmac.new(
        service.encode(), f"activities:{field}".encode(), hashlib.sha256
    ).hexdigest()
