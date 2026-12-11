"""StudentAchievements: stats, merged certificates, in-progress courses."""

import datetime as dt
from uuid import UUID, uuid4

from app.modules.identity.application.student_achievements import StudentAchievements
from app.shared.actor import Role
from app.shared.contracts.identity import UserRef, UserStatus
from app.shared.contracts.student_profile import (
    AchievementBadge,
    AchievementCourse,
    ShowcaseCertificate,
)

USER = uuid4()
NOW = dt.datetime(2026, 12, 1, tzinfo=dt.UTC)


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
            locale="ru",
            emis_status=None,
        )


class _Source:
    def __init__(self) -> None:
        self.locales: list[str] = []

    async def certificates(
        self, user_id: UUID, locale: str
    ) -> list[ShowcaseCertificate]:
        self.locales.append(locale)
        return [
            ShowcaseCertificate(
                uuid4(), "Course cert", dt.date(2026, 11, 1), "u", "lms"
            ),
            ShowcaseCertificate(uuid4(), "School cert", None, None),
        ]

    async def courses_enrolled(self, user_id: UUID) -> list[AchievementCourse]:
        return [
            AchievementCourse(uuid4(), "Done", 100, "c"),
            AchievementCourse(uuid4(), "Half", 40, None),
            AchievementCourse(uuid4(), "New", 0, None),
        ]

    async def badges_earned(self, user_id: UUID, locale: str) -> list[AchievementBadge]:
        return [AchievementBadge(uuid4(), "B", None, NOW, "Done")]


async def test_stats_count_every_enrolled_course_and_completed_ones() -> None:
    data = await StudentAchievements(identity=_Identity(), source=_Source()).of(
        USER, USER
    )
    assert [c.completed for c in data.courses] == [True, False, False]
    assert [c.progress_pct for c in data.courses] == [100, 40, 0]
    assert data.stats.courses_enrolled == 3
    assert data.stats.courses_completed == 1
    assert data.stats.badges == 1
    assert data.stats.certificates == 2


async def test_school_and_lms_certificates_are_merged_with_their_source() -> None:
    source = _Source()
    data = await StudentAchievements(identity=_Identity(), source=source).of(USER, USER)
    assert {c.source for c in data.certificates} == {"lms", "school"}
    assert data.certificates[0].url == "u"
    assert data.certificates[1].issued_at is None
    assert source.locales == ["ru"]
    assert data.badges[0].course_title == "Done"
