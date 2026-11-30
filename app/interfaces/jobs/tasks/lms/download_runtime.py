"""Task `lms.download_runtime`: download, extract and activate a runtime version."""

from uuid import UUID

from app.interfaces.jobs.broker import broker
from app.interfaces.jobs.context import get_container


@broker.task(task_name="lms.download_runtime")
async def download_runtime(asset_id: str, token: str) -> bool:
    """Run the download; a failure is stored on the row for the admin page."""
    service = get_container().lms.runtime_assets
    if service is None:
        return False
    ok: bool = await service.download(UUID(asset_id), token)
    return ok
