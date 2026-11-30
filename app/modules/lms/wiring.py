"""Assembly of the LMS module: authoring and learning (task I1)."""

import hashlib
import hmac
from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from app.modules.ai.domain.requests import AiRequestSpec
from app.modules.lms.application.badges import BadgeService
from app.modules.lms.application.engagement.service import EngagementService
from app.modules.lms.application.exam_templates import (
    ExamFrameLinks,
    ExamFrames,
    ExamTemplateService,
    RenderExamQuestion,
)
from app.modules.lms.application.h5p_links import H5PLinks
from app.modules.lms.application.html_widget_links import HtmlWidgetLinks
from app.modules.lms.application.learning.audience import StudentGroupLookup
from app.modules.lms.application.media_urls import MediaUrls, configure_media_urls
from app.modules.lms.application.public_course_ops import LmsCourseOpsImpl
from app.modules.lms.application.runtime_assets import RuntimeAssetService
from app.modules.lms.infrastructure.exam_template_store import SqlExamTemplateStore
from app.modules.lms.infrastructure.learning.uow import SqlLearningUnitOfWork
from app.modules.lms.infrastructure.runtime_archive import unpack
from app.modules.lms.infrastructure.runtime_asset_repository import (
    SqlRuntimeAssetRepository,
)
from app.modules.lms.infrastructure.runtime_fetch import SafeRuntimeFetcher
from app.modules.lms.ports.h5p_store import H5PObjectStore
from app.modules.lms.ports.runtime_assets import RuntimeObjectStore
from app.modules.lms.wiring_authoring import AuthoringServices, build_authoring
from app.modules.lms.wiring_cartridge import CartridgeServices, build_cartridge
from app.modules.lms.wiring_engagement import build_engagement
from app.modules.lms.wiring_learning import LearningServices, build_learning
from app.shared.contracts.academic import GroupDirectory, ScheduleQueries
from app.shared.contracts.files import FilesApi
from app.shared.contracts.identity import IdentityDirectory
from app.shared.wiring import ModuleDeps

# AI requests this module declares; the AI module publishes them at startup.
AI_REQUESTS: tuple[AiRequestSpec, ...] = ()


@dataclass(slots=True)
class LmsModule:
    """`container.lms`: course authoring and student learning."""

    authoring: AuthoringServices
    learning: LearningServices
    cartridge: CartridgeServices
    course_ops: LmsCourseOpsImpl
    engagement: EngagementService
    badges: BadgeService
    runtime_assets: RuntimeAssetService | None = None
    exam_templates: ExamTemplateService | None = None
    exam_render: RenderExamQuestion | None = None


def h5p_signing_key(deps: ModuleDeps, label: bytes = b"ihsp-lms-h5p-links") -> bytes:
    """Derive a URL signing key from the S3 secret (a production secret).

    H5P packages and HTML widgets use different labels, so their tokens differ.
    """
    secret = deps.settings.s3.secret_key.get_secret_value().encode()
    return hmac.new(secret, label, hashlib.sha256).digest()


def build(
    deps: ModuleDeps,
    *,
    identity: IdentityDirectory,
    files: FilesApi,
    h5p_store: H5PObjectStore | None = None,
    groups: GroupDirectory | None = None,
    students: ScheduleQueries | None = None,
    runtime_store: RuntimeObjectStore | None = None,
) -> LmsModule:
    """Build authoring first; learning freezes step previews through authoring.

    ``h5p_store`` is the object storage of the files module (S3); without it H5P
    packages are kept in process memory (tests). ``students`` resolves the group
    of a student for the audience rules; without it group rules match nobody.
    """
    configure_media_urls(
        MediaUrls(deps.settings.urls.api, h5p_signing_key(deps, b"ihsp-lms-media-urls"))
    )
    links = H5PLinks(h5p_signing_key(deps), deps.clock, h5p_store)
    widget_links = HtmlWidgetLinks(
        h5p_signing_key(deps, b"ihsp-lms-html-widget-links"), deps.clock, h5p_store
    )
    exam_templates = ExamTemplateService(
        SqlExamTemplateStore(deps.sessionmaker),
        lms_origin=deps.settings.urls.lms,
        admin_origin=deps.settings.urls.admin,
    )
    exam_links = ExamFrameLinks(
        h5p_signing_key(deps, b"ihsp-lms-exam-frames"), deps.clock
    )
    authoring = build_authoring(
        deps,
        identity=identity,
        files=files,
        h5p_links=links,
        widget_links=widget_links,
        groups=groups,
        exam_params=exam_templates.check_blocks,
    )
    student_group = _student_group(students) if students is not None else None
    runtime_assets = (
        RuntimeAssetService(
            SqlRuntimeAssetRepository(deps.sessionmaker),
            runtime_store,
            SafeRuntimeFetcher(),
            unpack,
            deps.clock,
            deps.kicker,
        )
        if runtime_store is not None
        else None
    )
    engagement = build_engagement(deps, identity=identity, student_group=student_group)
    learning = build_learning(
        deps,
        identity=identity,
        preview_revisions=authoring.ensure_preview_revision,
        files=files,
        h5p_links=links,
        widget_links=widget_links,
        student_group=student_group,
        step_lock=engagement.require_unlocked,
        runtime_assets=runtime_assets,
        exam_frames=ExamFrames(exam_templates, exam_links),
    )
    cartridge = build_cartridge(deps, identity=identity, files=files)
    course_ops = LmsCourseOpsImpl(
        apply_outline_ops=authoring.apply_outline_ops,
        apply_course_plan=authoring.apply_course_plan,
        get_step_draft=authoring.get_step_draft,
        save_step_draft=authoring.save_step_draft,
        get_pending_changes=authoring.get_pending_changes,
        publish_course=authoring.publish_course,
        restore_version=authoring.restore_version,
        get_course_settings=authoring.get_course_settings,
        update_course_settings=authoring.update_course_settings,
        update_course_details=authoring.update_course_details,
        list_course_staff=authoring.list_course_staff,
        add_course_staff=authoring.add_course_staff,
        remove_course_staff=authoring.remove_course_staff,
        list_course_students=learning.list_course_students,
        get_attempt=learning.get_attempt,
        override_score=learning.override_score,
        set_access_rule=authoring.set_access_rule,
    )
    return LmsModule(
        authoring=authoring,
        learning=learning,
        cartridge=cartridge,
        course_ops=course_ops,
        engagement=engagement,
        badges=BadgeService(_learning_uow(deps), files, deps.clock),
        runtime_assets=runtime_assets,
        exam_templates=exam_templates,
        exam_render=RenderExamQuestion(_learning_uow(deps), exam_templates, exam_links),
    )


def _learning_uow(deps: ModuleDeps) -> Callable[[], SqlLearningUnitOfWork]:
    """Return a factory of learning transactions."""

    def factory() -> SqlLearningUnitOfWork:
        return SqlLearningUnitOfWork(
            deps.sessionmaker,
            deps.outbox_writer,
            deps.audit_writer,
            deps.outbox_committed_hook,
        )

    return factory


def _student_group(students: ScheduleQueries) -> StudentGroupLookup:
    """Return a lookup of the group of an active student."""

    async def lookup(user_id: UUID) -> UUID | None:
        student = await students.get_student(user_id)
        if student is None or student.status != "active":
            return None
        return student.group_id

    return lookup
