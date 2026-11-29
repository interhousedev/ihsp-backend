"""legal_0005: default drafts are inserted as drafts and never overwrite a series."""

import asyncio

from tests.models.conftest import DatabaseFactory, run_alembic

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

SEED = (
    "INSERT INTO legal.documents (id, kind, app_scope, version, status, title, "
    "body_markdown, published_at) VALUES "
    "(gen_random_uuid(), 'terms', 'global', 1, 'published', "
    '\'{"ru": "old"}\', \'{"ru": "old"}\', now()), '
    "(gen_random_uuid(), 'ai', 'global', 1, 'draft', "
    '\'{"ru": "mine"}\', \'{"ru": "mine"}\', NULL)'
)
ROWS = (
    "SELECT kind, app_scope, status, version, published_at, body_markdown "
    "FROM legal.documents ORDER BY kind, version"
)


async def test_default_drafts_fill_only_empty_series(
    new_database: DatabaseFactory,
) -> None:
    """Empty series get an unpublished draft with the precedence clause; a
    published or edited series is untouched, also after a downgrade and rerun."""
    url = await new_database()
    await asyncio.to_thread(run_alembic, url, "upgrade", "legal_0004")
    engine = create_async_engine(url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text(SEED))
        for _ in range(2):
            await asyncio.to_thread(run_alembic, url, "upgrade", "legal_0005")
            async with engine.connect() as conn:
                rows = (await conn.execute(text(ROWS))).all()
            by_kind = {(r.kind, r.app_scope): r for r in rows}
            assert len(rows) == 7
            assert by_kind[("terms", "global")].status == "published"
            assert by_kind[("terms", "global")].body_markdown == {"ru": "old"}
            assert by_kind[("ai", "global")].body_markdown == {"ru": "mine"}
            new = [r for r in rows if r.kind not in ("terms", "ai")]
            assert {(r.kind, r.app_scope) for r in new} == {
                ("privacy", "global"),
                ("biometric", "global"),
                ("admission_privacy", "admission"),
                ("admission_terms", "admission"),
                ("admission_disclaimer", "admission"),
            }
            for row in new:
                assert (row.status, row.version, row.published_at) == (
                    "draft",
                    1,
                    None,
                )
                assert "преимущественную силу имеет версия на русском" in (
                    row.body_markdown["ru"]
                )
                assert "rus tilidagi versiya ustun" in row.body_markdown["uz"]
                assert "Russian version prevails" in row.body_markdown["en"]
            await asyncio.to_thread(run_alembic, url, "downgrade", "legal_0004")
        async with engine.connect() as conn:
            kinds = (await conn.execute(text("SELECT kind FROM legal.documents"))).all()
        assert sorted(k for (k,) in kinds) == ["ai", "terms"]
    finally:
        await engine.dispose()
