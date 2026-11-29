"""Use cases: translations of course content (read, edit, review, AI drafts).

The source is the draft in the course language: the course title, description and
summary, the section titles of the draft outline and the translatable fields of
every step in the outline. A field is keyed by (entity kind, entity id, path); the
learner side reads the same keys. A human edit is stored as reviewed; an AI draft
as a draft for the teacher to review.
"""

from collections.abc import Sequence
from typing import Literal, Protocol
from uuid import UUID, uuid4

from app.modules.lms.application.authoring.access import access_to, load_course
from app.modules.lms.application.authoring.uow_factory import UowFactory
from app.modules.lms.domain.authoring.entities import Course
from app.modules.lms.domain.authoring.errors import (
    StepNotFoundError,
    TranslationFieldUnknownError,
    TranslationLanguageInvalidError,
)
from app.modules.lms.domain.authoring.outline import sections_of
from app.modules.lms.domain.authoring.permissions import EDIT, VIEW_DRAFTS
from app.modules.lms.domain.step_content import StepContent
from app.modules.lms.domain.translations import (
    TRANSLATION_MAX_FIELDS,
    TRANSLATION_MAX_TOKENS,
    TRANSLATION_SCHEMA_NAME,
    TRANSLATION_SYSTEM,
    TranslationDraft,
    TranslationVariant,
    extract_fields,
    field_states,
    is_html_field,
    parse_translation,
    source_hash,
    text_fields,
    translation_batches,
    translation_message,
)
from app.modules.lms.ports.block_variant_store import BlockVariantStore
from app.modules.lms.ports.lesson_ai import LessonModel
from app.modules.lms.ports.translation_store import (
    ContentTranslationStore,
    FieldKey,
    Origin,
    ReviewStatus,
    StoredTranslation,
    TranslationWrite,
)
from app.modules.notebooks.domain.artifacts.strict import to_strict_schema
from app.shared.actor import Actor
from app.shared.limits import LimitsProvider
from app.shared.lms_scopes import COURSES_WRITE
from app.shared.rate_limit import RateLimiter
from app.shared.rich_text import sanitize_html
from app.shared.tasks import TaskKicker

from pydantic import BaseModel

TASK_NAME = "lms.draft_translations"
# A second draft of the same course, language and step within this window
# returns the job already started instead of queueing another one.
DRAFT_DEDUPE_SECONDS = 300
# (entity kind, entity id) -> {field path: source text}
Sources = dict[tuple[str, str], dict[str, str]]


class TranslationFieldView(BaseModel):
    """One field: its source text, the translation and its state."""

    entity_kind: str
    entity_id: str
    field_path: str
    source: str
    text: str | None
    status: Literal["missing", "stale", "current"]
    review: ReviewStatus | None
    origin: Origin | None


class TranslationsView(BaseModel):
    """The fields of a course (or one step) in one target language."""

    source_lang: str
    languages: list[str]
    fields: list[TranslationFieldView]


class TranslationJobView(BaseModel):
    """The queued AI draft job."""

    job_id: str


def _check_lang(course: Course, lang: str) -> None:
    if lang not in course.languages or lang == course.language:
        raise TranslationLanguageInvalidError(params={"field": "lang", "lang": lang})


async def _sources(
    uow_factory: UowFactory, course: Course, step_id: UUID | None
) -> Sources:
    """Return the source fields of the course, or of one of its steps."""
    in_outline = [
        raw for section in sections_of(course.draft_outline) for raw in section["steps"]
    ]
    if step_id is not None and str(step_id) not in in_outline:
        raise StepNotFoundError(params={"step_id": str(step_id)})
    async with uow_factory() as uow:
        steps = {str(s.id): s for s in await uow.steps.list_for_course(course.id)}
    result: Sources = {}
    if step_id is None:
        result[("course", str(course.id))] = text_fields(
            {
                "title": course.title,
                "description": course.description,
                "summary": course.summary,
            }
        )
        for section in sections_of(course.draft_outline):
            result[("section", str(section["id"]))] = text_fields(
                {"title": section.get("title")}
            )
    for raw in in_outline if step_id is None else [str(step_id)]:
        step = steps.get(raw)
        if step is not None:
            content = StepContent.model_validate(step.draft)
            result[("step", raw)] = extract_fields(content)
    return {entity: fields for entity, fields in result.items() if fields}


def _by_key(stored: Sequence[StoredTranslation]) -> dict[FieldKey, StoredTranslation]:
    return {item.key: item for item in stored}


def _views(
    sources: Sources,
    stored: dict[FieldKey, StoredTranslation],
    only: set[FieldKey] | None = None,
) -> list[TranslationFieldView]:
    views: list[TranslationFieldView] = []
    for (kind, entity_id), fields in sources.items():
        variants = {
            path: TranslationVariant(item.text, item.source_hash)
            for path in fields
            if (item := stored.get(FieldKey(kind, entity_id, path))) is not None
        }
        states = field_states(fields, variants)
        for path, source in fields.items():
            key = FieldKey(kind, entity_id, path)
            if only is not None and key not in only:
                continue
            item = stored.get(key)
            views.append(
                TranslationFieldView(
                    entity_kind=kind,
                    entity_id=entity_id,
                    field_path=path,
                    source=source,
                    text=item.text if item else None,
                    status=states[path],
                    review=item.status if item else None,
                    origin=item.origin if item else None,
                )
            )
    return views


def _known(sources: Sources, key: FieldKey) -> str:
    """Return the source text of the field, or raise when it does not exist."""
    text = sources.get((key.entity_kind, key.entity_id), {}).get(key.field_path)
    if text is None:
        raise TranslationFieldUnknownError(
            params={
                "entity_kind": key.entity_kind,
                "entity_id": key.entity_id,
                "field_path": key.field_path,
            }
        )
    return text


def _clean(path: str, text: str) -> str:
    return sanitize_html(text) if is_html_field(path) else text


class _Base:
    def __init__(self, uow_factory: UowFactory, store: ContentTranslationStore) -> None:
        """Store the collaborators."""
        self.uow_factory = uow_factory
        self.store = store

    async def _course(
        self, actor: Actor, course_id: UUID, lang: str, *, write: bool
    ) -> Course:
        async with self.uow_factory() as uow:
            course = await load_course(uow, course_id)
            access = await access_to(uow, actor, course_id)
        if write:
            access.require(EDIT)
            access.require_scope(COURSES_WRITE)
        else:
            access.require(EDIT, VIEW_DRAFTS)
            access.require_read_scope()
        _check_lang(course, lang)
        return course

    async def _view(
        self,
        course: Course,
        lang: str,
        sources: Sources,
        only: set[FieldKey] | None = None,
    ) -> TranslationsView:
        stored = await self.store.list(course.id, lang=lang, entities=list(sources))
        return TranslationsView(
            source_lang=course.language,
            languages=list(course.languages),
            fields=_views(sources, _by_key(stored), only),
        )


class GetTranslations(_Base):
    """The fields of a course or one step in a target language."""

    async def execute(
        self, actor: Actor, course_id: UUID, lang: str, step_id: UUID | None = None
    ) -> TranslationsView:
        """Return every source field with its translation state."""
        course = await self._course(actor, course_id, lang, write=False)
        sources = await _sources(self.uow_factory, course, step_id)
        return await self._view(course, lang, sources)


class SaveTranslations(_Base):
    """Store human translations; they are reviewed at once."""

    async def execute(
        self,
        actor: Actor,
        course_id: UUID,
        lang: str,
        items: Sequence[tuple[FieldKey, str]],
    ) -> TranslationsView:
        """Write the fields; return them in the GET shape."""
        course = await self._course(actor, course_id, lang, write=True)
        sources = await _sources(self.uow_factory, course, None)
        writes = [
            TranslationWrite(
                key=key,
                lang=lang,
                text=_clean(key.field_path, text),
                source_hash=source_hash(_known(sources, key)),
                status="reviewed",
                origin="human",
                updated_by=actor.user_id,
            )
            for key, text in items
        ]
        await self.store.upsert(course.id, writes)
        return await self._view(course, lang, sources, {k for k, _ in items})


class ReviewTranslations(_Base):
    """Mark drafted translations as reviewed."""

    async def execute(
        self, actor: Actor, course_id: UUID, lang: str, keys: Sequence[FieldKey]
    ) -> TranslationsView:
        """Mark the fields reviewed; return them in the GET shape."""
        course = await self._course(actor, course_id, lang, write=True)
        sources = await _sources(self.uow_factory, course, None)
        for key in keys:
            _known(sources, key)
        await self.store.mark_reviewed(course.id, lang, list(keys), actor.user_id)
        return await self._view(course, lang, sources, set(keys))


class RecentJobs(Protocol):
    """Remembers a job id per key for a while (Redis in production)."""

    async def claim(self, key: str, job_id: str, ttl_seconds: int) -> str | None:
        """Store ``job_id`` unless a job holds the key; return that job's id."""
        ...

    async def get(self, key: str) -> str | None:
        """Return the job id holding the key, if any."""
        ...


class StartTranslationDraft(_Base):
    """Queue an AI draft of the missing and stale fields."""

    def __init__(
        self,
        uow_factory: UowFactory,
        store: ContentTranslationStore,
        kicker: TaskKicker | None,
        limits: LimitsProvider,
        limiter: RateLimiter,
        recent: RecentJobs,
    ) -> None:
        """Store the collaborators."""
        super().__init__(uow_factory, store)
        self.kicker = kicker
        self.limits = limits
        self.limiter = limiter
        self.recent = recent

    async def execute(
        self, actor: Actor, course_id: UUID, lang: str, step_id: UUID | None = None
    ) -> TranslationJobView:
        """Check access and the step, then enqueue the job (once per 5 minutes)."""
        course = await self._course(actor, course_id, lang, write=True)
        await _sources(self.uow_factory, course, step_id)
        key = f"lms_translation_job:{course_id}:{lang}:{step_id or 'course'}"
        running = await self.recent.get(key)
        if running is not None:
            return TranslationJobView(job_id=running)
        limits = await self.limits.for_actor(actor)
        await self.limiter.hit(
            f"lms_translation:{actor.user_id}",
            limit=limits.values.lms_ai_chat_per_minute,
            window_seconds=60,
        )
        job_id = str(uuid4())
        running = await self.recent.claim(key, job_id, DRAFT_DEDUPE_SECONDS)
        if running is not None:
            return TranslationJobView(job_id=running)
        if self.kicker is not None:
            await self.kicker.kick(
                TASK_NAME,
                course_id=str(course_id),
                lang=lang,
                step_id=str(step_id) if step_id else None,
                user_id=str(actor.user_id),
                job_id=job_id,
            )
        return TranslationJobView(job_id=job_id)


def _needs_draft(item: StoredTranslation | None, source: str) -> bool:
    """Missing fields, and stale ones no human wrote or reviewed."""
    if item is None or not item.text.strip():
        return True
    if item.source_hash == source_hash(source):
        return False
    return item.origin == "ai" and item.status == "draft"


class DraftTranslations:
    """The job: translate missing and stale fields with the model, store drafts.

    Fields of blocks that have a whole-block variant in the language are skipped:
    learners see the variant there, not the field translations.
    """

    def __init__(
        self,
        uow_factory: UowFactory,
        store: ContentTranslationStore,
        model: LessonModel,
        variants: BlockVariantStore,
    ) -> None:
        """Store the collaborators."""
        self.uow_factory = uow_factory
        self.store = store
        self.model = model
        self.variants = variants

    async def _covered(self, course_id: UUID, lang: str) -> set[tuple[str, str]]:
        """Return (step id, block path prefix) of the blocks that have a variant."""
        return {
            (str(item.step_id), f"b:{item.block_id}/")
            for item in await self.variants.list(course_id, lang=lang)
        }

    async def execute(
        self, course_id: UUID, lang: str, step_id: UUID | None, user_id: UUID
    ) -> int:
        """Draft the fields; return how many were stored."""
        async with self.uow_factory() as uow:
            course = await load_course(uow, course_id)
        _check_lang(course, lang)
        sources = await _sources(self.uow_factory, course, step_id)
        stored = _by_key(
            await self.store.list(course_id, lang=lang, entities=list(sources))
        )
        covered = await self._covered(course_id, lang)
        todo = [
            (key, text)
            for (kind, entity_id), fields in sources.items()
            for path, text in fields.items()
            if not (
                kind == "step" and (entity_id, path[: path.find("/") + 1]) in covered
            )
            and _needs_draft(stored.get(key := FieldKey(kind, entity_id, path)), text)
        ][:TRANSLATION_MAX_FIELDS]
        keys = {f"{k.entity_kind}|{k.entity_id}|{k.field_path}": k for k, _ in todo}
        texts = {name: text for name, (_, text) in zip(keys, todo, strict=True)}
        schema = to_strict_schema(TranslationDraft)
        written = 0
        for batch in translation_batches(list(texts.items())):
            # The batch helpers detect HTML by the path suffix: keep it in the name.
            data = await self.model.complete_json(
                task="lms_translation",
                system=TRANSLATION_SYSTEM,
                messages=[
                    {
                        "role": "user",
                        "content": translation_message(course.language, lang, batch),
                    }
                ],
                schema_name=TRANSLATION_SCHEMA_NAME,
                schema=schema,
                max_tokens=TRANSLATION_MAX_TOKENS,
            )
            parsed = parse_translation(TranslationDraft.model_validate(data), batch)
            touched = {(keys[n].entity_kind, keys[n].entity_id) for n in parsed}
            fresh = _by_key(
                await self.store.list(course_id, lang=lang, entities=list(touched))
            )
            writes = [
                TranslationWrite(
                    key=keys[name],
                    lang=lang,
                    text=_clean(keys[name].field_path, text),
                    source_hash=source_hash(texts[name]),
                    status="draft",
                    origin="ai",
                    updated_by=user_id,
                )
                for name, text in parsed.items()
                # A human may have written the field while the model ran.
                if _needs_draft(fresh.get(keys[name]), texts[name])
            ]
            await self.store.upsert(course_id, writes)
            written += len(writes)
        return written
