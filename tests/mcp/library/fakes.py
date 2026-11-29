"""A small LibraryServices fake for the library and librarian server tests."""

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any
from uuid import UUID

from app.shared.actor import Actor
from app.shared.ids import new_id


@dataclass
class FakeListSubjects:
    """`catalogue.list_subjects`: fixed subjects; records each call."""

    calls: list[dict[str, Any]] = field(default_factory=list)
    subject_id: UUID = field(default_factory=new_id)

    async def execute(
        self, actor: Actor, *, include_empty: bool, accept_language: str | None
    ) -> list[SimpleNamespace]:
        self.calls.append({"actor": actor, "include_empty": include_empty})
        return [
            SimpleNamespace(
                id=self.subject_id,
                name="Physics",
                code="PHY",
                parent_id=None,
                item_count=3,
            )
        ]


def fake_library() -> SimpleNamespace:
    """Only the use cases the tests reach; extend per tool."""
    return SimpleNamespace(catalogue=SimpleNamespace(list_subjects=FakeListSubjects()))
