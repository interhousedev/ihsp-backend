"""Port: the uploaded exam templates (lms.exam_templates)."""

from typing import Any, Protocol
from uuid import UUID

from app.modules.lms.domain.exam_templates import (
    ExamDevice,
    ExamTemplate,
    ExamTemplateKind,
)


class ExamTemplateStore(Protocol):
    """One template per (kind, variant)."""

    async def list_all(self) -> list[ExamTemplate]:
        """Return every stored template."""
        ...

    async def get(
        self, kind: ExamTemplateKind, variant: ExamDevice
    ) -> ExamTemplate | None:
        """Return the stored template, or None."""
        ...

    async def put(
        self,
        kind: ExamTemplateKind,
        variant: ExamDevice,
        source: str,
        params_schema: list[dict[str, Any]],
        updated_by: UUID | None,
    ) -> ExamTemplate:
        """Insert or replace the template; return it."""
        ...

    async def delete(self, kind: ExamTemplateKind, variant: ExamDevice) -> bool:
        """Delete the template; return whether one existed."""
        ...
