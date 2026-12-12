"""Items on PostgreSQL: compare-and-set lock and bulk latest reviews."""

from dataclasses import replace
from datetime import timedelta

from app.bootstrap import common  # noqa: F401  (registers every model)
from app.modules.admission.domain.errors import AdmissionConflictError
from app.modules.admission.domain.items import Item
from app.modules.admission.infrastructure.items_repository import SqlItemRepository
from app.modules.admission.ports.items import StoredReview
from app.shared.ids import new_id
from tests.admission.unit.fakes import NOW

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

STUDENT = new_id()


def _item(title: str) -> Item:
    return Item(id=new_id(), student_id=STUDENT, kind="activity", title=title)


def _review(item: Item, seq: int, status: str = "ready") -> StoredReview:
    return StoredReview(
        id=new_id(),
        student_id=STUDENT,
        target_kind="item",
        target_id=item.id,
        input_hash=f"h{seq}-{item.id}"[:64],
        task="t",
        model="m",
        prompt_version="1",
        rubric_version=None,
        schema_version="1",
        words_version=None,
        grades={},
        overall=None,
        payload={"seq": seq},
        safety_flag="none",  # type: ignore[arg-type]
        status=status,  # type: ignore[arg-type]
        created_at=NOW + timedelta(seconds=seq),
    )


async def test_stale_lock_version_is_a_conflict(db_session: AsyncSession) -> None:
    """ADM-ITEM-SQL-01: a stale lock_version is rejected by the UPDATE itself."""
    repo = SqlItemRepository(db_session)
    stored = await repo.add(_item("Founder"))
    first = await repo.update(replace(stored, title="CEO"))
    assert first.title == "CEO" and first.lock_version == 1
    with pytest.raises(AdmissionConflictError):
        await repo.update(replace(stored, title="Stale"))
    again = await repo.get(stored.id)
    assert again is not None and again.title == "CEO" and again.lock_version == 1


async def test_latest_reviews_one_query_newest_ready(db_session: AsyncSession) -> None:
    """ADM-ITEM-SQL-02: bulk lookup returns the newest ready review per item."""
    repo = SqlItemRepository(db_session)
    a, b, c = [await repo.add(_item(t)) for t in ("A", "B", "C")]
    await repo.add_review(_review(a, 1))
    newest_a = await repo.add_review(_review(a, 2))
    await repo.add_review(_review(a, 3, status="failed"))
    only_b = await repo.add_review(_review(b, 1))
    got = await repo.latest_reviews("item", [a.id, b.id, c.id])
    assert set(got) == {a.id, b.id}
    assert got[a.id].id == newest_a.id and got[b.id].id == only_b.id
    assert await repo.latest_reviews("item", []) == {}
