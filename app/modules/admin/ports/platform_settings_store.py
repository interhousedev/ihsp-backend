"""Storage port of the platform settings."""

from typing import Any, Protocol
from uuid import UUID


class PlatformSettingsWriter(Protocol):
    """Writes settings rows inside the caller's transaction (no commit)."""

    async def write(self, values: dict[str, Any], *, updated_by: UUID) -> None:
        """Insert or update the given keys."""
        ...

    async def delete(self, keys: list[str]) -> None:
        """Remove the given keys (missing keys are fine)."""
        ...


class PlatformSettingsStore(Protocol):
    """Reads the key-value rows of ``admin.platform_settings``."""

    async def read_all(self) -> dict[str, Any]:
        """Return every stored key with its value."""
        ...
