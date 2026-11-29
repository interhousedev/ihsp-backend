"""Cron schedule of the background tasks (Asia/Tashkent), read by the scheduler.

The scheduler (`python -m app scheduler`) sends each task by name, so tasks are not
imported here; a test checks that every name below is a registered task.

Run exactly one scheduler replica: taskiq has no leader election, so two
schedulers send every entry twice. The jobs that must not overlap themselves
(`academic.sync_all`) also hold a Redis `SET NX` lock while they run.
"""

from dataclasses import dataclass, field
from typing import Any

from app.settings import Settings
from app.shared.features import Feature, is_enabled

from taskiq.abc.schedule_source import ScheduleSource
from taskiq.scheduler.scheduled_task import ScheduledTask

TIMEZONE = "Asia/Tashkent"

# Same slots as `app.interfaces.jobs.tasks.academic.sync_all.SYNC_SLOTS`.
SYNC_SLOTS: tuple[tuple[str, str], ...] = (
    ("11:30", "30 11 * * *"),
    ("15:00", "0 15 * * *"),
    ("20:00", "0 20 * * *"),
)

EVERY_MINUTE = "* * * * *"
EVERY_5_MINUTES = "*/5 * * * *"
EVERY_10_MINUTES = "*/10 * * * *"


@dataclass(frozen=True, slots=True)
class CronJob:
    """One cron entry: task name, cron expression and fixed keyword arguments."""

    task_name: str
    cron: str
    kwargs: dict[str, Any] = field(default_factory=dict)

    @property
    def schedule_id(self) -> str:
        """Stable id (restarts of the scheduler keep the same ids)."""
        slot = self.kwargs.get("slot")
        return f"{self.task_name}@{slot}" if slot else self.task_name


CRON_JOBS: tuple[CronJob, ...] = (
    *(CronJob("academic.sync_all", cron, {"slot": slot}) for slot, cron in SYNC_SLOTS),
    CronJob("academic.generate_lessons", "0 2 * * *"),
    CronJob("media.deliver_pending", EVERY_10_MINUTES),
    CronJob("academic.lesson_reminders", EVERY_MINUTE),
    CronJob("academic.absence_digests", "*/15 12-20 * * 1-5"),
    CronJob("academic.temporary_mark_reminders", "*/15 12-20 * * 1-5"),
    CronJob("academic.generate_assessments", "30 2,20 * * *"),
    CronJob("academic.assessment_reminders", "30 7 * * *"),
    CronJob("academic.retry_student_syncs", EVERY_5_MINUTES),
    CronJob("academic.resume_sync_all", EVERY_5_MINUTES),
    CronJob("notify.dispatch_due", EVERY_MINUTE),
    CronJob("admin.start_scheduled_broadcasts", EVERY_MINUTE),
    CronJob("admin.finish_broadcasts", EVERY_5_MINUTES),
    CronJob("notify.purge_old", "30 3 * * *"),
    CronJob("admission.deadline_reminders", "5 * * * *"),
    CronJob("files.cleanup_expired", "0 3 * * *"),
    CronJob("files.warn_expiring", "0 10 * * *"),
    CronJob("files.purge_pending", "15 * * * *"),
    CronJob("files.sweep_processing", EVERY_10_MINUTES),
    CronJob("links.flush_hits", EVERY_5_MINUTES),
    CronJob("links.release_slugs", "45 3 * * *"),
    CronJob("identity.apply_otp_resets", EVERY_10_MINUTES),
    CronJob("identity.purge_deleted_users", "0 4 * * *"),
    CronJob("identity.purge_mcp_call_log", "25 4 * * *"),
    CronJob("identity.offer_mcp_scopes", "0 10 * * *"),
    CronJob("mail.purge", "30 4 * * *"),
    CronJob("mail.check_bounces", "5 * * * *"),
    CronJob("mail.sweep", EVERY_10_MINUTES),
    CronJob("lms.prune_revisions", "0 5 * * *"),
    CronJob("lms.engagement_nudges", "0 17 * * 1-5"),
    CronJob("lms.certificate_sweep", EVERY_5_MINUTES),
    CronJob("ai.purge_admin_chats", "15 3 * * *"),
    CronJob("ai.purge_usage_events", "40 3 * * *"),
    CronJob("ai.purge_web_pages", "50 3 * * *"),
    CronJob("bootstrap.cleanup_otp_messages", EVERY_MINUTE),
    CronJob("notebooks.refresh_summaries", EVERY_MINUTE),
    CronJob("notebooks.sweep_stuck", EVERY_10_MINUTES),
    CronJob("notebooks.sweep_sources", "30 3 * * *"),
    CronJob("notebooks.purge_deleted", "15 4 * * *"),
    CronJob("notebooks.purge_shared", "45 4 * * *"),
    CronJob("notebooks.sweep_auto_notebooks", "20,50 * * * *"),
    CronJob("notebooks.embed_passages", EVERY_10_MINUTES),
    CronJob("library.rollup_stats", "10 2 * * *"),
    CronJob("library.purge", "10 4 * * *"),
    CronJob("library.rights_review", "40 4 * * *"),
    CronJob("library.backfill_semantic_index", "50 4 * * *"),
    CronJob("library.remind_queue", "30 7 * * *"),
    CronJob("faces.purge_old", "35 4 * * *"),
    CronJob("privacy.cleanup_exports", "25 * * * *"),
    CronJob("activities.settle_announcements", EVERY_5_MINUTES),
    CronJob("activities.mark_draft_no_shows", "*/15 * * * *"),
    CronJob("activities.rate_events", "*/15 * * * *"),
    CronJob("activities.expire_transfers", "20 * * * *"),
    CronJob("activities.graduation_alerts", "0 9 * * 1"),
    CronJob("activities.media.purge", "40 * * * *"),
)


# Task-name prefixes that stop being scheduled while their feature is switched off.
JOB_FEATURES: tuple[tuple[str, Feature], ...] = (
    ("notebooks.embed_passages", Feature.VECTOR_SEARCH),
    ("notebooks.", Feature.NOTEBOOKS),
    ("mail.", Feature.MAIL),
    ("lms.", Feature.LMS),
    ("ai.", Feature.AI_ASSISTANT),
    ("library.", Feature.LIBRARY),
)


def enabled_jobs(
    settings: Settings, jobs: tuple[CronJob, ...] = CRON_JOBS
) -> tuple[CronJob, ...]:
    """The jobs whose feature (`FEATURES__...`) is on; the others are not sent."""
    off = tuple(
        prefix for prefix, feature in JOB_FEATURES if not is_enabled(settings, feature)
    )
    return tuple(job for job in jobs if not job.task_name.startswith(off))


def scheduled_tasks(jobs: tuple[CronJob, ...] = CRON_JOBS) -> list[ScheduledTask]:
    """The jobs as taskiq schedules (cron in Tashkent time)."""
    return [
        ScheduledTask(
            task_name=job.task_name,
            labels={},
            args=[],
            kwargs=dict(job.kwargs),
            schedule_id=job.schedule_id,
            cron=job.cron,
            cron_offset=TIMEZONE,
        )
        for job in jobs
    ]


class CronScheduleSource(ScheduleSource):
    """ScheduleSource that serves `CRON_JOBS` (minus the switched-off features)."""

    def __init__(
        self,
        jobs: tuple[CronJob, ...] = CRON_JOBS,
        settings: Settings | None = None,
    ) -> None:
        """Keep the jobs (defaults to the project schedule) and filter by `settings`."""
        self._jobs = jobs if settings is None else enabled_jobs(settings, jobs)

    async def get_schedules(self) -> list[ScheduledTask]:
        """Return the cron entries."""
        return scheduled_tasks(self._jobs)
