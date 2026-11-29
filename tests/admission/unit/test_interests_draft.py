"""The interests drafter reads the student's own admission application."""

from types import SimpleNamespace
from typing import Any

from app.modules.admission.application.interests_draft import (
    AdmissionInterestsDrafter,
)
from app.modules.admission.domain.profile_details import Interests
from app.shared.actor import Actor, Role
from app.shared.contracts.profile_privacy import NoAdmissionDataError
from app.shared.ids import new_id

import pytest


class _Uow:
    def __init__(self, interests: Interests, titles: list[str]) -> None:
        async def none(*_: Any, **__: Any) -> None:
            return None

        async def get_interests(_: Any) -> Interests:
            return interests

        async def items(_: Any) -> list[Any]:
            return [SimpleNamespace(kind="activity", title=t) for t in titles]

        self.career = SimpleNamespace(plan=none)
        self.profile_details = SimpleNamespace(
            get_interests=get_interests, get_quiz=none
        )
        self.profiles = SimpleNamespace(get=none)
        self.items = SimpleNamespace(list_for=items)

    async def __aenter__(self) -> "_Uow":
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


class _Runs:
    async def history(self, student_id: Any, *, limit: int) -> list[Any]:
        return []


ACTOR = Actor(new_id(), frozenset({Role.STUDENT}))


async def test_draft_joins_interests_and_activities_without_repeats() -> None:
    uow = _Uow(
        Interests(("data_science",), ("education",)), ["Chess club", "Chess club"]
    )
    draft = AdmissionInterestsDrafter(lambda: uow, _Runs())  # type: ignore[arg-type]
    text = await draft.execute(ACTOR, "en")
    assert text == "data science; education; Chess club"
    assert await draft.execute(ACTOR, "en") == text


async def test_draft_without_data_raises() -> None:
    draft = AdmissionInterestsDrafter(
        lambda: _Uow(Interests(), []), _Runs()  # type: ignore[arg-type]
    )
    with pytest.raises(NoAdmissionDataError):
        await draft.execute(ACTOR, "en")
