"""Profile privacy over HTTP: defaults, confirmation, student-only, limits, import."""

from types import SimpleNamespace
from uuid import UUID

from app.interfaces.http.dependencies import get_actor
from app.interfaces.http.v1.id import ROUTERS as ID_ROUTERS
from app.modules.identity.application.profile_privacy import ProfilePrivacyService
from app.shared.actor import Actor, Role
from app.shared.base_error import UnauthorizedError
from app.shared.contracts.profile_privacy import (
    NoAdmissionDataError,
    ProfilePrivacy,
)
from tests.conftest import HttpClientFactory
from tests.identity.http.conftest import Api
from tests.identity.support import World

import pytest

URL = "/v1/id/me/profile-privacy"
BODY = {
    "show_photo": True,
    "show_certificates": False,
    "show_courses": True,
    "show_badges": False,
    "discoverable": False,
    "interests": "robotics, chess",
}


class MemoryPrivacy:
    """In-memory `ProfilePrivacyRepository`."""

    def __init__(self) -> None:
        self.rows: dict[UUID, ProfilePrivacy] = {}

    async def get(self, user_id: UUID) -> ProfilePrivacy | None:
        return self.rows.get(user_id)

    async def save(self, privacy: ProfilePrivacy) -> None:
        self.rows[privacy.user_id] = privacy


class NoDrafts:
    """An admission source with nothing to draft from."""

    async def execute(self, actor: Actor, locale: str) -> str:
        raise NoAdmissionDataError()


@pytest.fixture
async def privacy_api(auth_world: World, http_client: HttpClientFactory) -> Api:
    """The identity routes with the real service over an in-memory store."""
    holder: dict[str, Actor | None] = {"actor": None}

    def current_actor() -> Actor:
        actor = holder["actor"]
        if actor is None:
            raise UnauthorizedError(support_details="no test actor")
        return actor

    service = ProfilePrivacyService(MemoryPrivacy(), auth_world.clock)
    service.attach_interests_source(NoDrafts())
    client = await http_client(
        ID_ROUTERS,
        {get_actor: current_actor},
        identity=SimpleNamespace(auth=auth_world.auth, profile_privacy=service),
    )
    return Api(client=client, world=auth_world, holder=holder)


async def test_defaults_before_the_first_save(privacy_api: Api) -> None:
    api = privacy_api
    api.login_as(await api.world.add_user(roles={Role.STUDENT}))

    body = (await api.client.get(URL)).json()

    assert body == {
        "show_photo": False,
        "show_certificates": True,
        "show_courses": True,
        "show_badges": True,
        "discoverable": True,
        "interests": "",
        "confirmed_at": None,
    }


async def test_put_stores_the_choices_and_confirms(privacy_api: Api) -> None:
    api = privacy_api
    api.login_as(await api.world.add_user(roles={Role.STUDENT}))

    saved = await api.client.put(URL, json=BODY)
    again = (await api.client.get(URL)).json()

    assert saved.status_code == 200
    assert saved.json()["confirmed_at"] is not None
    assert again == saved.json()
    assert again["show_photo"] is True and again["discoverable"] is False
    assert again["interests"] == "robotics, chess"


@pytest.mark.parametrize("role", [Role.TEACHER, Role.ADMIN])
async def test_others_get_403(privacy_api: Api, role: Role) -> None:
    api = privacy_api
    api.login_as(await api.world.add_user(roles={role}))

    for response in (
        await api.client.get(URL),
        await api.client.put(URL, json=BODY),
        await api.client.post(f"{URL}/interests/import-admission"),
    ):
        assert response.status_code == 403
        assert response.json()["type"] == "identity/profile-privacy-student-only"


async def test_interests_are_limited_to_1000_characters(privacy_api: Api) -> None:
    api = privacy_api
    api.login_as(await api.world.add_user(roles={Role.STUDENT}))

    too_long = await api.client.put(URL, json={**BODY, "interests": "x" * 1001})
    exact = await api.client.put(URL, json={**BODY, "interests": "x" * 1000})

    assert too_long.status_code == 422
    assert exact.status_code == 200


async def test_import_without_admission_data_is_404(privacy_api: Api) -> None:
    api = privacy_api
    api.login_as(await api.world.add_user(roles={Role.STUDENT}))

    response = await api.client.post(f"{URL}/interests/import-admission")

    assert response.status_code == 404
    assert response.json()["type"] == "identity/no-admission-data"
