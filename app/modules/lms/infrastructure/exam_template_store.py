"""ExamTemplateStore on Postgres (lms.exam_templates) and in memory (tests)."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.modules.lms.domain.exam_templates import (
    ExamDevice,
    ExamTemplate,
    ExamTemplateKind,
    parse_params_schema,
)
from app.modules.lms.infrastructure.orm.exam_template import ExamTemplateRow
from app.shared.ids import new_id

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


def _template(row: ExamTemplateRow) -> ExamTemplate:
    return ExamTemplate(
        kind=row.kind,  # type: ignore[arg-type]
        variant=row.variant,  # type: ignore[arg-type]
        source=row.source,
        params_schema=parse_params_schema(list(row.params_schema)),
        id=row.id,
        updated_by=row.updated_by,
        updated_at=row.updated_at,
    )


class SqlExamTemplateStore:
    """Upsert by (kind, variant), on short transactions."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        """Store the session factory."""
        self.sessionmaker = sessionmaker

    async def list_all(self) -> list[ExamTemplate]:
        """Return every stored template."""
        query = select(ExamTemplateRow).order_by(
            ExamTemplateRow.kind, ExamTemplateRow.variant
        )
        async with self.sessionmaker() as db:
            rows = (await db.scalars(query)).all()
        return [_template(row) for row in rows]

    async def get(
        self, kind: ExamTemplateKind, variant: ExamDevice
    ) -> ExamTemplate | None:
        """Return the stored template, or None."""
        query = select(ExamTemplateRow).where(
            ExamTemplateRow.kind == kind, ExamTemplateRow.variant == variant
        )
        async with self.sessionmaker() as db:
            row = await db.scalar(query)
        return _template(row) if row is not None else None

    async def put(
        self,
        kind: ExamTemplateKind,
        variant: ExamDevice,
        source: str,
        params_schema: list[dict[str, Any]],
        updated_by: UUID | None,
    ) -> ExamTemplate:
        """Insert or replace the template; return it."""
        insert_stmt = insert(ExamTemplateRow).values(
            id=new_id(),
            kind=kind,
            variant=variant,
            source=source,
            params_schema=params_schema,
            updated_by=updated_by,
        )
        stmt = insert_stmt.on_conflict_do_update(
            constraint="uq_exam_templates_kind_variant",
            set_={
                "source": insert_stmt.excluded.source,
                "params_schema": insert_stmt.excluded.params_schema,
                "updated_by": insert_stmt.excluded.updated_by,
                "updated_at": func.now(),
            },
        ).returning(ExamTemplateRow)
        async with self.sessionmaker() as db:
            row = (await db.scalars(stmt)).one()
            await db.commit()
        return _template(row)

    async def delete(self, kind: ExamTemplateKind, variant: ExamDevice) -> bool:
        """Delete the template; return whether one existed."""
        stmt = delete(ExamTemplateRow).where(
            ExamTemplateRow.kind == kind, ExamTemplateRow.variant == variant
        )
        async with self.sessionmaker() as db:
            result = await db.execute(stmt)
            await db.commit()
        return bool(getattr(result, "rowcount", 0))


class MemoryExamTemplateStore:
    """In-process templates (tests and runs without a database)."""

    def __init__(self) -> None:
        """Start empty."""
        self.items: dict[tuple[str, str], ExamTemplate] = {}

    async def list_all(self) -> list[ExamTemplate]:
        """Return every stored template."""
        return [self.items[key] for key in sorted(self.items)]

    async def get(
        self, kind: ExamTemplateKind, variant: ExamDevice
    ) -> ExamTemplate | None:
        """Return the stored template, or None."""
        return self.items.get((kind, variant))

    async def put(
        self,
        kind: ExamTemplateKind,
        variant: ExamDevice,
        source: str,
        params_schema: list[dict[str, Any]],
        updated_by: UUID | None,
    ) -> ExamTemplate:
        """Insert or replace the template; return it."""
        old = self.items.get((kind, variant))
        template = ExamTemplate(
            kind=kind,
            variant=variant,
            source=source,
            params_schema=parse_params_schema(params_schema),
            id=old.id if old is not None else new_id(),
            updated_by=updated_by,
            updated_at=datetime.now(UTC),
        )
        self.items[(kind, variant)] = template
        return template

    async def delete(self, kind: ExamTemplateKind, variant: ExamDevice) -> bool:
        """Delete the template; return whether one existed."""
        return self.items.pop((kind, variant), None) is not None
