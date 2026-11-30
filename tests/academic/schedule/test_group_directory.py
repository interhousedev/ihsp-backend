"""The sp groups directory: list, roster visibility, curator toggle, homeroom."""

from app.shared.actor import Role
from tests.academic.schedule.conftest import Api
from tests.academic.schedule.env import Env


async def test_list_is_sorted_naturally_with_counts(env: Env, api: Api) -> None:
    """2TN10 comes after 2TN2; hidden groups are skipped."""
    curator = env.teacher()
    second = await env.group("2TN2", curator=curator)
    await env.group("2TN10")
    await env.group("2TN1")
    await env.student(second)
    api.as_role(Role.STUDENT)

    response = await api.client.get("/v1/sp/groups")

    body = response.json()
    assert [g["name"] for g in body] == ["2TN1", "2TN2", "2TN10"]
    row = body[1]
    assert row["students_count"] == 1
    assert row["curator"]["user_id"] == str(curator.id)
    assert row["head_student"] is None and row["homeroom"] is None


async def test_hidden_roster_is_null_for_an_outsider_only(env: Env, api: Api) -> None:
    """Outsider: null; curator, admin and a member see the students."""
    curator = env.teacher()
    group = await env.group("2TN2", curator=curator)
    other = await env.group("2TN3")
    member = await env.student(group)
    outsider = await env.student(other, first_name="Bobur", last_name="Aliyev")
    api.as_role(Role.ADMIN)
    await api.client.patch(
        f"/v1/admin/groups/{group.id}", json={"students_hidden": True}
    )
    url = f"/v1/sp/groups/{group.id}"

    api.as_role(Role.STUDENT, user_id=outsider.id)
    assert (await api.client.get(url)).json()["students"] is None
    for actor_id, role in (
        (member.id, Role.STUDENT),
        (curator.id, Role.TEACHER),
        (None, Role.ADMIN),
    ):
        api.as_role(role, user_id=actor_id)
        students = (await api.client.get(url)).json()["students"]
        assert [s["user_id"] for s in students] == [str(member.id)]


async def test_visible_roster_is_shown_to_everyone(env: Env, api: Api) -> None:
    """By default any student sees the roster."""
    group = await env.group("2TN2")
    member = await env.student(group)
    api.as_role(Role.STUDENT)

    body = (await api.client.get(f"/v1/sp/groups/{group.id}")).json()

    assert [s["user_id"] for s in body["students"]] == [str(member.id)]


async def test_only_the_curator_or_admin_toggles_visibility(env: Env, api: Api) -> None:
    """Another teacher gets 403; the curator and an admin succeed."""
    curator = env.teacher()
    group = await env.group("2TN2", curator=curator)
    url = f"/v1/sp/groups/{group.id}/visibility"

    api.as_role(Role.TEACHER)
    denied = await api.client.put(url, json={"students_hidden": True})
    api.as_role(Role.TEACHER, user_id=curator.id)
    done = await api.client.put(url, json={"students_hidden": True})
    api.as_role(Role.ADMIN)
    shown = await api.client.put(url, json={"students_hidden": False})

    assert denied.status_code == 403
    assert done.status_code == 204 and shown.status_code == 204
    api.as_role(Role.STUDENT)
    assert (await api.client.get(f"/v1/sp/groups/{group.id}")).json()[
        "students_hidden"
    ] is False


async def test_homeroom_round_trips_through_admin_routes(env: Env, api: Api) -> None:
    """PATCH sets and clears the homeroom; GET shows it."""
    group = await env.group("2TN2")
    api.as_role(Role.ADMIN)

    patched = await api.client.patch(
        f"/v1/admin/groups/{group.id}", json={"homeroom": "204"}
    )
    read = await api.client.get(f"/v1/admin/groups/{group.id}")
    api.as_role(Role.STUDENT)
    listed = (await api.client.get("/v1/sp/groups")).json()
    api.as_role(Role.ADMIN)
    cleared = await api.client.patch(
        f"/v1/admin/groups/{group.id}", json={"homeroom": None}
    )

    assert patched.json()["homeroom"] == "204" and read.json()["homeroom"] == "204"
    assert listed[0]["homeroom"] == "204"
    assert cleared.json()["homeroom"] is None
