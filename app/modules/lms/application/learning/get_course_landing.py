"""Use case: the landing page of a course (UF-LMS-01)."""

from dataclasses import replace
from uuid import UUID

from app.modules.lms.application.learning.audience import AudienceGate, CourseAccess
from app.modules.lms.application.learning.step_context import staff_access
from app.modules.lms.application.learning.translated import (
    LearnerTranslations,
    translate_course,
    translate_manifest,
)
from app.modules.lms.application.learning.types import UowFactory
from app.modules.lms.application.learning.views import (
    LearningLandingAuthorView,
    LearningLandingBadgeView,
    LearningLandingEnrolmentView,
    LearningLandingSectionView,
    LearningLandingStepView,
    LearningLandingTierView,
    LearningLandingView,
    LearningPersonRefView,
)
from app.modules.lms.application.media_urls import media_urls
from app.modules.lms.domain.access_rules import AccessState
from app.modules.lms.domain.badges import LOCALES, describe_rule
from app.modules.lms.domain.learning.access import EDIT
from app.modules.lms.domain.learning.entities import (
    LearningCourse,
    LiveVersion,
    StaffMember,
)
from app.modules.lms.domain.learning.errors import CourseNotFoundError
from app.modules.lms.domain.learning.landing import (
    can_enrol,
    landing_visible,
    publicly_viewable,
)
from app.modules.lms.ports.badge_repository import StoredBadge
from app.modules.lms.ports.learning.unit_of_work import LearningUnitOfWork
from app.shared.actor import Actor
from app.shared.clock import Clock
from app.shared.contracts.course_certificates import CourseCertificateTiers
from app.shared.contracts.identity import IdentityDirectory


def _locale(lang: str | None, fallback: str) -> str:
    """Return the interface locale of the page: ``lang``, the course's, or en."""
    for value in (lang, fallback):
        code = (value or "")[:2].lower()
        if code in LOCALES:
            return code
    return "en"


def _pick(texts: dict[str, str], locale: str) -> str:
    """Return the text in ``locale``, else English, else any filled one."""
    filled = (t for t in (texts.get(locale), texts.get("en"), *texts.values()) if t)
    return next(filled, "")


async def _shown_badges(uow: LearningUnitOfWork, course_id: UUID) -> list[StoredBadge]:
    """Return the enabled badges, unless staff hide the ones not yet earned."""
    if not await uow.badges.show_locked(course_id):
        return []
    return [b for b in await uow.badges.for_course(course_id) if b.enabled]


class GetCourseLanding:
    """Describe a course to someone deciding whether to take it."""

    def __init__(
        self,
        uow_factory: UowFactory,
        identity: IdentityDirectory,
        clock: Clock,
        gate: AudienceGate,
        translations: LearnerTranslations | None = None,
    ) -> None:
        """Store collaborators."""
        self.uow_factory = uow_factory
        self.identity = identity
        self.clock = clock
        self.gate = gate
        self.translations = translations
        self.certificates: CourseCertificateTiers | None = None

    def bind_certificates(self, certificates: CourseCertificateTiers) -> None:
        """Set the certificate levels source; certificates are wired after the LMS."""
        self.certificates = certificates

    async def execute(
        self,
        actor: Actor,
        slug: str,
        *,
        preview: bool = False,
        lang: str | None = None,
    ) -> LearningLandingView:
        """Return the landing in ``lang``; hidden courses look missing (404)."""
        async with self.uow_factory() as uow:
            course = await uow.courses.get_by_slug(slug)
            if course is None:
                raise CourseNotFoundError(params={"slug": slug})
            staff = await staff_access(uow, actor, course.id)
            enrollment = await uow.enrollments.get(course.id, actor.user_id)
            previewing = preview and staff.can(EDIT)
            if not landing_visible(
                course,
                enrolled=enrollment is not None,
                is_staff=staff.is_staff,
                previewing=previewing,
            ):
                raise CourseNotFoundError(params={"slug": slug})
            access = await self.gate.require_visible(uow, actor, course.id)
            version = (
                await uow.versions.get(course.live_version_id)
                if course.live_version_id
                else None
            )
            members = await uow.staff.list_on_page(course.id)
            badges = await _shown_badges(uow, course.id)
        locale = _locale(lang, course.language)
        course, version = await self._translate(course, version, lang)
        return await self._describe(
            course,
            version,
            members,
            access,
            badges,
            locale,
            enrolled=enrollment is not None,
            previewing=previewing,
        )

    async def execute_public(
        self, slug: str, lang: str | None = None
    ) -> LearningLandingView:
        """Return the landing of a publicly visible course for a guest; else 404."""
        async with self.uow_factory() as uow:
            course = await uow.courses.get_by_slug(slug)
            if course is None or not publicly_viewable(course):
                raise CourseNotFoundError(params={"slug": slug})
            version = (
                await uow.versions.get(course.live_version_id)
                if course.live_version_id
                else None
            )
            members = await uow.staff.list_on_page(course.id)
            access = await self.gate.require_visible(uow, None, course.id)
            badges = await _shown_badges(uow, course.id)
        locale = _locale(lang, course.language)
        course, version = await self._translate(course, version, lang)
        return await self._describe(
            course,
            version,
            members,
            access,
            badges,
            locale,
            enrolled=False,
            previewing=False,
        )

    async def _translate(
        self, course: LearningCourse, version: LiveVersion | None, lang: str | None
    ) -> tuple[LearningCourse, LiveVersion | None]:
        """Return the course and its outline in ``lang`` (source when missing)."""
        if self.translations is None:
            return course, version
        manifest = version.manifest if version else None
        lookup = await self.translations.outline(course, manifest, lang)
        if version is not None:
            version = replace(
                version, manifest=translate_manifest(version.manifest, lookup)
            )
        return translate_course(course, lookup), version

    async def _describe(
        self,
        course: LearningCourse,
        version: LiveVersion | None,
        members: list[StaffMember],
        access: CourseAccess,
        badges: list[StoredBadge],
        locale: str,
        *,
        enrolled: bool,
        previewing: bool,
    ) -> LearningLandingView:
        """Build the landing view."""
        users = await self.identity.get_users([m.user_id for m in members])
        sections = version.manifest.sections if version else ()
        section_titles = {s.id: s.title for s in sections}
        step_titles = {
            step.step_id: step.title
            for s in sections
            for step in s.steps
            if access.step(step.step_id) is not AccessState.HIDDEN
        }
        tiers = (
            await self.certificates.course_tiers(course.id)
            if self.certificates is not None
            else []
        )
        return LearningLandingView(
            id=course.id,
            slug=course.slug,
            title=course.title,
            friendly_name=course.friendly_name,
            summary=course.summary,
            description=course.description,
            cover_file_id=course.cover_file_id,
            cover_url=media_urls().course(course.id, "cover", course.cover_file_id),
            banner_file_id=course.banner_file_id,
            banner_url=media_urls().course(course.id, "banner", course.banner_file_id),
            accent_color=course.accent_color,
            language=course.language,
            level=course.level,
            workload_hours_per_week=course.workload_hours_per_week,
            duration_weeks=course.duration_weeks,
            tags=list(course.tags),
            outcomes=list(course.outcomes),
            requirements=list(course.requirements),
            audience=list(course.audience),
            publish_state=course.publish_state,
            preview=previewing,
            authors=[
                LearningLandingAuthorView(
                    user=LearningPersonRefView(
                        id=u.id, first_name=u.first_name, last_name=u.last_name
                    ),
                    role=m.role,
                )
                for m in members
                if (u := users.get(m.user_id)) is not None
            ],
            syllabus=[
                LearningLandingSectionView(
                    title=section.title,
                    steps=[
                        LearningLandingStepView(title=s.title)
                        for s in section.steps
                        if access.step(s.step_id) is not AccessState.HIDDEN
                    ],
                )
                for section in (version.manifest.sections if version else [])
            ],
            enrolment=LearningLandingEnrolmentView(
                open=course.enrolment_open,
                starts_at=course.enrolment_starts_at,
                ends_at=course.enrolment_ends_at,
                can_enrol=access.state is AccessState.OPEN
                and can_enrol(course, enrolled=enrolled, now=self.clock.now()),
                enrolled=enrolled,
            ),
            badges=[
                LearningLandingBadgeView(
                    id=b.id,
                    title=_pick(b.design.name, locale),
                    description=_pick(b.design.description, locale),
                    image_url=media_urls().badge(b.id, b.design.image_file_id),
                    requirement=describe_rule(
                        b.rule, locale, section_titles, step_titles
                    ),
                )
                for b in badges
            ],
            certificate_tiers=[
                LearningLandingTierView(
                    key=t.key,
                    label=_pick(t.label, locale),
                    min_pct=t.min_pct,
                    require_optional=t.require_optional,
                )
                for t in tiers
            ],
        )
