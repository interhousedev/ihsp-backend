"""Student profiles over HTTP: privacy flags, GPA by group, search limits."""

import datetime as dt
from collections.abc import Sequence
from uuid import UUID, uuid4

from app.interfaces.http.dependencies import get_actor
from app.interfaces.http.v1.sp_students import ROUTERS
from app.modules.identity.application.student_profile import StudentProfiles
from app.shared.actor import Actor, Role
from app.shared.contracts.identity import UserRef, UserStatus
from app.shared.contracts.profile_privacy import ProfilePrivacy
from app.shared.contracts.student_profile import (
    ShowcaseBadge,
    ShowcaseCertificate,
    ShowcaseCourse,
    StudentGroup,
)
from tests.conftest import HttpClientFactory

import pytest
from httpx import AsyncClient

G1 = StudentGroup(uuid4(), "10-A")
G2 = StudentGroup(uuid4(), "10-B")


def _user(name: str, roles: frozenset[Role] = frozenset({Role.STUDENT})) -> UserRef:
    return UserRef(
        id=uuid4(),
        login=None,
        first_name=name,
        last_name="Test",
        middle_name=None,
        roles=roles,
        status=UserStatus.ACTIVE,
        locale="en",
        emis_status=None,
    )


class Identity:
    def __init__(self, users: Sequence[UserRef]) -> None:
        self.users = {u.id: u for u in users}

    async def get_user(self, user_id: UUID) -> UserRef | None:
        return self.users.get(user_id)

    async def search_users(
        self, query: str, *, roles: Sequence[Role] = (), limit: int = 20
    ) -> list[UserRef]:
        found = [
            u for u in self.users.values() if query.lower() in u.first_name.lower()
        ]
        return found[:limit]

    async def photo_urls(
        self, user_ids: Sequence[UUID], ttl_seconds: int | None = None
    ) -> dict[UUID, str]:
        return {u: f"https://photo/{u}" for u in user_ids}


class Privacy:
    def __init__(self) -> None:
        self.rows: dict[UUID, ProfilePrivacy] = {}

    async def for_users(self, user_ids: Sequence[UUID]) -> dict[UUID, ProfilePrivacy]:
        return {u: self.rows.get(u, ProfilePrivacy(user_id=u)) for u in user_ids}


class Standing:
    def __init__(self) -> None:
        self.groups: dict[UUID, StudentGroup] = {}

    async def group_of(self, user_id: UUID) -> StudentGroup | None:
        return self.groups.get(user_id)

    async def gpa(self, user_id: UUID) -> float | None:
        return 4.5

    async def rating_place(self, user_id: UUID) -> int | None:
        return 3


class Showcase:
    async def certificates(  # type: ignore[no-untyped-def]
        self, user_id: UUID, locale: str
    ):
        return [ShowcaseCertificate(uuid4(), "Cert", dt.date(2026, 1, 1), None)]

    async def courses_passed(self, user_id: UUID):  # type: ignore[no-untyped-def]
        return [ShowcaseCourse(uuid4(), "Course", dt.datetime(2026, 1, 1))]

    async def badges(self, user_id: UUID, locale: str):  # type: ignore[no-untyped-def]
        return [ShowcaseBadge(uuid4(), "Badge", None)]


class World:
    def __init__(
        self,
        client: AsyncClient,
        *,
        owner: UserRef,
        privacy: Privacy,
        standing: Standing,
        holder: dict[str, Actor],
    ) -> None:
        self.client = client
        self.owner = owner
        self.privacy = privacy
        self.standing = standing
        self.holder = holder

    def login(self, user: UserRef) -> None:
        self.holder["a"] = Actor(user_id=user.id, roles=user.roles)


@pytest.fixture
async def world(http_client: HttpClientFactory) -> World:
    owner = _user("Owner")
    viewer = _user("Viewer")
    others = [_user(f"Many{i}") for i in range(30)]
    teacher = _user("Teach", frozenset({Role.TEACHER}))
    privacy, standing = Privacy(), Standing()
    standing.groups[owner.id] = G1
    holder: dict[str, Actor] = {}
    ident = Identity([owner, viewer, teacher, *others])
    ident.viewer = viewer  # type: ignore[attr-defined]
    ident.teacher = teacher  # type: ignore[attr-defined]
    profiles = StudentProfiles(
        identity=ident, privacy=privacy, showcase=Showcase(), standing=standing
    )
    client = await http_client(
        ROUTERS, {get_actor: lambda: holder["a"]}, student_profiles=profiles
    )
    w = World(client, owner=owner, privacy=privacy, standing=standing, holder=holder)
    w.viewer = viewer  # type: ignore[attr-defined]
    w.teacher = teacher  # type: ignore[attr-defined]
    return w


def _url(w: World) -> str:
    return f"/v1/sp/students/{w.owner.id}/profile"


async def test_defaults_hide_photo_show_sections(world: World) -> None:
    world.login(world.viewer)  # type: ignore[attr-defined]
    body = (await world.client.get(_url(world))).json()
    assert body["photo_url"] is None
    assert body["certificates"] and body["courses_passed"] and body["badges"]
    assert body["rating_place"] == 3


@pytest.mark.parametrize(
    ("flag", "field"),
    [
        ("show_certificates", "certificates"),
        ("show_courses", "courses_passed"),
        ("show_badges", "badges"),
    ],
)
async def test_each_flag_hides_its_section_but_not_for_staff(
    world: World, flag: str, field: str
) -> None:
    world.privacy.rows[world.owner.id] = ProfilePrivacy(
        user_id=world.owner.id, **{flag: False}
    )
    world.login(world.viewer)  # type: ignore[attr-defined]
    assert (await world.client.get(_url(world))).json()[field] is None
    world.login(world.teacher)  # type: ignore[attr-defined]
    assert (await world.client.get(_url(world))).json()[field]


async def test_photo_and_interests_follow_flags(world: World) -> None:
    world.privacy.rows[world.owner.id] = ProfilePrivacy(
        user_id=world.owner.id, show_photo=True, interests="chess"
    )
    world.login(world.viewer)  # type: ignore[attr-defined]
    body = (await world.client.get(_url(world))).json()
    assert body["photo_url"] and body["interests"] == "chess"
    world.privacy.rows[world.owner.id] = ProfilePrivacy(
        user_id=world.owner.id, discoverable=False, interests="chess"
    )
    assert (await world.client.get(_url(world))).json()["interests"] is None


async def test_gpa_same_group_vs_other_group_vs_staff(world: World) -> None:
    viewer = world.viewer  # type: ignore[attr-defined]
    world.login(viewer)
    world.standing.groups[viewer.id] = G2
    assert (await world.client.get(_url(world))).json()["gpa"] is None
    world.standing.groups[viewer.id] = G1
    assert (await world.client.get(_url(world))).json()["gpa"] == 4.5
    world.login(world.teacher)  # type: ignore[attr-defined]
    assert (await world.client.get(_url(world))).json()["gpa"] == 4.5


async def test_search_min_length_and_limit(world: World) -> None:
    world.login(world.viewer)  # type: ignore[attr-defined]
    assert (await world.client.get("/v1/sp/students/search?q=a")).status_code == 422
    resp = await world.client.get("/v1/sp/students/search?q=many")
    assert resp.status_code == 200
    assert len(resp.json()) == 20
    assert resp.json()[0]["photo_url"] is None
