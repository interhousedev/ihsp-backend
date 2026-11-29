"""The course landing lists the course badges and the certificate levels."""

from types import SimpleNamespace
from uuid import UUID

from app.interfaces.http.dependencies import get_actor
from app.interfaces.http.v1.lms_learning import ROUTERS
from app.modules.lms.application.badges import BadgeService
from app.modules.lms.infrastructure.learning.uow import SqlLearningUnitOfWork
from app.modules.lms.wiring_learning import LearningServices
from app.shared.actor import Actor
from app.shared.clock import Clock
from app.shared.contracts.course_certificates import CertificateTierInfo
from app.shared.wiring import ModuleDeps
from tests.conftest import HttpClientFactory
from tests.fakes.certificates.world import FakeFiles
from tests.lms.learning.builders import add_staff, content, seed_course, text_block

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


class FakeTiers:
    """Certificate levels of one course; nothing for the others."""

    def __init__(self, course_id: UUID) -> None:
        self.course_id = course_id

    async def course_tiers(self, course_id: UUID) -> list[CertificateTierInfo]:
        if course_id != self.course_id:
            return []
        return [
            CertificateTierInfo(
                "pass", {"en": "Pass", "ru": "Зачёт", "uz": "Oʻtdi"}, None
            ),
            CertificateTierInfo(
                "honours",
                {"en": "Honours", "ru": "С отличием", "uz": "Imtiyozli"},
                90,
            ),
            CertificateTierInfo(
                "extra",
                {"en": "Distinction", "ru": "С особым отличием", "uz": "Alo"},
                90,
                True,
            ),
        ]


async def test_landing_lists_badges_with_requirements_and_tiers(
    maker: async_sessionmaker[AsyncSession],
    http_client: HttpClientFactory,
    learning: LearningServices,
    deps: ModuleDeps,
    clock: Clock,
    caller: dict[str, Actor],
    teacher: Actor,
    student: Actor,
) -> None:
    """Enabled course badges come with a localized requirement; tiers follow."""

    def uow() -> SqlLearningUnitOfWork:
        return SqlLearningUnitOfWork(
            deps.sessionmaker,
            deps.outbox_writer,
            deps.audit_writer,
            deps.outbox_committed_hook,
        )

    client = await http_client(
        ROUTERS,
        {get_actor: lambda: caller["actor"]},
        lms=SimpleNamespace(
            learning=learning,
            badges=BadgeService(uow, FakeFiles(), clock),  # type: ignore[arg-type]
        ),
    )
    course = await seed_course(maker, steps=[("s1", content("One", text_block()))])
    await add_staff(maker, course, teacher.user_id, permissions=("review", "edit"))
    caller["actor"] = teacher
    created = await client.post(
        f"/v1/lms/courses/{course.id}/badges",
        json={
            "name": {"en": "Starter", "ru": "Новичок", "uz": "Boshlovchi"},
            "description": {"en": "First steps"},
            "design": {"icon": "star", "shape": "circle", "color": "#336699"},
            "rule": {
                "event": "step_completed",
                "condition": {"op": "count_gte", "value": 3},
            },
        },
    )
    assert created.status_code == 201, created.text

    caller["actor"] = student
    await learning.enroll_in_course.execute(student, course.id)
    url = f"/v1/lms/courses/{course.slug}/landing"
    plain = (await client.get(url, params={"lang": "en"})).json()
    assert plain["certificate_tiers"] == []

    learning.get_course_landing.bind_certificates(FakeTiers(course.id))
    en = (await client.get(url, params={"lang": "en"})).json()
    ru = (await client.get(url, params={"lang": "ru"})).json()

    assert en["badges"] == [
        {
            "id": created.json()["id"],
            "title": "Starter",
            "description": "First steps",
            "image_url": None,
            "requirement": "Complete 3 lessons",
        }
    ]
    assert ru["badges"][0]["title"] == "Новичок"
    assert ru["badges"][0]["description"] == "First steps"
    assert ru["badges"][0]["requirement"] == "Пройти 3 урока"
    assert en["certificate_tiers"] == [
        {"key": "pass", "label": "Pass", "min_pct": None, "require_optional": False},
        {
            "key": "honours",
            "label": "Honours",
            "min_pct": 90,
            "require_optional": False,
        },
        {
            "key": "extra",
            "label": "Distinction",
            "min_pct": 90,
            "require_optional": True,
        },
    ]
    assert ru["certificate_tiers"][1]["label"] == "С отличием"
