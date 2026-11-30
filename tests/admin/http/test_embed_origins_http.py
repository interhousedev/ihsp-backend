"""GET/PUT /v1/lms/embed-origins over the real settings table."""

from app.interfaces.http.dependencies import get_actor
from app.interfaces.http.v1.lms_embed_origins import ROUTERS
from app.shared.actor import Actor, Role
from tests.admin.conftest import Stack
from tests.conftest import HttpClientFactory

from httpx import AsyncClient

URL = "/v1/lms/embed-origins"


async def _client(
    stack: Stack, http_client: HttpClientFactory, actor: Actor
) -> AsyncClient:
    return await http_client(
        ROUTERS, overrides={get_actor: lambda: actor}, admin=stack.admin
    )


async def test_admin_adds_an_origin_and_everyone_reads_it(
    stack: Stack, http_client: HttpClientFactory
) -> None:
    client = await _client(stack, http_client, stack.actor)

    put = await client.put(
        URL,
        json={
            "origins": [
                {"origin": "https://example.com/some/page", "label": "Example"},
                {"origin": "example.com", "label": "dup"},
                {"origin": "https://turbowarp.org", "label": "built in"},
            ]
        },
    )

    assert put.status_code == 200
    custom = [item for item in put.json() if not item["builtin"]]
    assert custom == [
        {"origin": "https://example.com", "label": "Example", "builtin": False}
    ]
    builtin = {item["origin"] for item in put.json() if item["builtin"]}
    assert {"https://scratch.mit.edu", "https://turbowarp.org"} <= builtin
    assert (await client.get(URL)).json() == put.json()


async def test_bad_and_own_origins_are_refused(
    stack: Stack, http_client: HttpClientFactory
) -> None:
    client = await _client(stack, http_client, stack.actor)

    for bad in ("http://example.com", "https://1.2.3.4", "https://a.com:8443"):
        response = await client.put(URL, json={"origins": [{"origin": bad}]})
        assert response.status_code == 422, bad
        assert response.json()["type"] == "lms/embed-origin-invalid"


async def test_teacher_cannot_change_the_list(
    stack: Stack, http_client: HttpClientFactory
) -> None:
    teacher = Actor(user_id=stack.actor.user_id, roles=frozenset({Role.TEACHER}))
    client = await _client(stack, http_client, teacher)

    response = await client.put(URL, json={"origins": [{"origin": "example.com"}]})

    assert response.status_code == 403
    assert (await client.get(URL)).status_code == 200
