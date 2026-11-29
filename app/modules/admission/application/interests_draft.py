"""Draft a student's profile interests from their own admission application."""

from typing import Final

from app.modules.admission.application.study_focus import load_study_focus
from app.modules.admission.ports.project_ideas import ProjectRunRepository
from app.modules.admission.ports.unit_of_work import UowFactory
from app.shared.actor import Actor
from app.shared.contracts.profile_privacy import INTERESTS_MAX, NoAdmissionDataError

_RUNS: Final = 1
_ACTIVITIES: Final = 8


def _distinct(parts: list[str]) -> list[str]:
    clean = (" ".join(p.split()) for p in parts)
    return list(dict.fromkeys(p for p in clean if p))


class AdmissionInterestsDrafter:
    """Join the stated interests, intended fields, activities and project topics."""

    def __init__(self, uow_factory: UowFactory, runs: ProjectRunRepository) -> None:
        """Keep the admission unit of work and the project-run store."""
        self._uow_factory = uow_factory
        self._runs = runs

    async def execute(self, actor: Actor, locale: str) -> str:
        """Return the draft; `NoAdmissionDataError` when the application is empty."""
        user_id = actor.user_id
        async with self._uow_factory() as uow:
            interests = await uow.profile_details.get_interests(user_id)
            focus = await load_study_focus(uow, user_id)
            items = await uow.items.list_for(user_id)
        parts = [f.replace("_", " ") for f in (*interests.fields, *interests.services)]
        parts += focus.labels(locale)
        parts += [i.title for i in items if i.kind == "activity" and i.title.strip()][
            :_ACTIVITIES
        ]
        for run in await self._runs.history(user_id, limit=_RUNS):
            parts += [run.brief.likes, run.brief.future_interest]
            parts += [p.title for p in run.projects]
        text = "; ".join(_distinct(parts))[:INTERESTS_MAX].strip()
        if not text:
            raise NoAdmissionDataError()
        return text
