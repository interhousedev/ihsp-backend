"""Port: learners' saved drafts of code blocks."""

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class CodeDraft:
    """The source, sample input and (web preview) files a learner left in a block.

    A multi-language block also keeps the language picked last (``runtime``) and
    the learner's code per language (``sources``).
    """

    source: str
    stdin: str
    files: dict[str, str] | None
    runtime: str | None = None
    sources: dict[str, str] | None = None


class CodeDraftStore(Protocol):
    """One draft per learner, step and block; a save replaces it."""

    async def get(
        self, user_id: UUID, step_id: UUID, block_id: str
    ) -> CodeDraft | None:
        """Return the draft or None."""
        ...

    async def save(
        self, user_id: UUID, step_id: UUID, block_id: str, draft: CodeDraft
    ) -> None:
        """Insert or replace the draft."""
        ...
