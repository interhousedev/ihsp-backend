"""GET /v1/sp/me/achievements: the signed-in user's own courses, badges, certs."""

import datetime as dt
from uuid import UUID, uuid4

from app.interfaces.http.dependencies import get_actor
from app.interfaces.http.v1.sp_students import ROUTERS
from app.modules.identity.application.student_achievements import StudentAchievements
from app.shared.actor import Actor, Role
from app.shared.contracts.identity import UserRef, UserStatus
from app.shared.contracts.student_profile import (
    AchievementBadge,
    AchievementCourse,
    ShowcaseCertificate,
)
from tests.conftest import HttpClientFactory

ME = uuid4()


class _Identity:
    async def get_user(self, user_id: UUID) -> UserRef | None:
        return UserRef(
            id=user_id,
            login=None,
            first_name="A",
            last_name="B",
            middle_name=None,
            roles=frozenset({Role.STUDENT}),
            status=UserStatus.ACTIVE,
            locale="en",
            emis_status=None,
        )


class _Source:
    def __init__(self) -> None:
        self.asked: list[UUID] = []

    async def certificates(
        self, user_id: UUID, locale: str
    ) -> list[ShowcaseCertificate]:
        return [ShowcaseCertificate(uuid4(), "Cert", dt.date(2026, 1, 1), "u", "lms")]

    async def courses_enrolled(self, user_id: UUID) -> list[AchievementCourse]:
        self.asked.append(user_id)
        return [
            AchievementCourse(uuid4(), "Done", 100, None),
            AchievementCourse(uuid4(), "Half", 50, "cover"),
        ]

    async def badges_earned(self, user_id: UUID, locale: str) -> list[AchievementBadge]:
        return [
            AchievementBadge(
                uuid4(), "Badge", None, dt.datetime(2026, 2, 1, tzinfo=dt.UTC), None
            )
        ]


async def test_my_achievements_reads_the_caller_only(
    http_client: HttpClientFactory,
) -> None:
    source = _Source()
    client = await http_client(
        ROUTERS,
        {get_actor: lambda: Actor(user_id=ME, roles=frozenset({Role.STUDENT}))},
        student_achievements=StudentAchievements(identity=_Identity(), source=source),
    )
    resp = await client.get("/v1/sp/me/achievements")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert source.asked == [ME]
    assert body["stats"] == {
        "courses_enrolled": 2,
        "courses_completed": 1,
        "badges": 1,
        "certificates": 1,
    }
    assert [c["completed"] for c in body["courses"]] == [True, False]
    assert body["certificates"][0]["source"] == "lms"
    assert body["badges"][0]["course_title"] is None
