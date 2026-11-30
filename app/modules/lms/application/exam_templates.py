"""Exam templates: administration, signed question frames and rendering.

``ExamTemplateService`` keeps the uploaded templates (built-in SAT and AP ones
when none is stored), checks the parameter values of exam blocks and renders
previews. ``ExamFrameLinks`` signs the URL of one question's frame (the step
view issues it, so the frame needs no cookie). ``RenderExamQuestion`` serves the
frame: it loads the pinned revision, builds the student context (no correct
answers) and renders it, or returns the fallback document.
"""

import base64
import hashlib
import hmac
import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Final, Literal
from urllib.parse import quote
from uuid import UUID

from app.modules.lms.application.learning.revision_loading import load_revision
from app.modules.lms.application.learning.types import UowFactory
from app.modules.lms.application.learning.views import LearningExamQuestionFrameView
from app.modules.lms.domain.embed_providers import DESMOS_ORIGIN
from app.modules.lms.domain.exam_default_templates import builtin_template
from app.modules.lms.domain.exam_render import (
    ExamRenderError,
    compile_template,
    fallback_document,
    question_context,
    render_question,
)
from app.modules.lms.domain.exam_templates import (
    EXAM_DEVICES,
    EXAM_TEMPLATE_KINDS,
    ExamDevice,
    ExamParamsInvalidError,
    ExamTemplate,
    ExamTemplateKind,
    ExamTemplateNotFoundError,
    ParamValue,
    TemplateParam,
    check_block_params,
    parse_params_schema,
    resolve_params,
)
from app.modules.lms.domain.learning.errors import StepNotFoundError
from app.modules.lms.domain.learning.exam import as_test, variant_of
from app.modules.lms.domain.step_content import (
    ExamBlock,
    ExamModule,
    ExamSection,
    Option,
    Question,
)
from app.modules.lms.domain.student_render import render_questions
from app.modules.lms.ports.exam_template_store import ExamTemplateStore
from app.shared.actor import Actor
from app.shared.clock import Clock

import structlog

log = structlog.get_logger(__name__)

EXAM_RENDER_PATH: Final = "/v1/lms/exam-render"
EXAM_FRAME_SECONDS: Final = 6 * 3600
_CACHE_SECONDS: Final = 30.0
SampleType = Literal["single", "multiple", "number", "text", "free"]


@dataclass(frozen=True, slots=True)
class ExamFrame:
    """A rendered frame document and the origins it may nest."""

    html: str
    frames: list[str]
    fallback: bool = False


def _nested(params: dict[str, ParamValue]) -> list[str]:
    """Return the origins the frame may nest: Desmos when the template shows it."""
    return [DESMOS_ORIGIN] if params.get("show_desmos") is True else []


class ExamTemplateService:
    """Stored templates (with the built-in fallback), checks and previews."""

    def __init__(
        self, store: ExamTemplateStore, *, lms_origin: str, admin_origin: str
    ) -> None:
        """Store the template store and the origins frames post messages to."""
        self.store = store
        self.lms_origin = lms_origin.rstrip("/")
        self.admin_origin = admin_origin.rstrip("/")
        self._cache: dict[tuple[str, str], tuple[float, ExamTemplate | None]] = {}

    async def resolve(
        self, kind: ExamTemplateKind, device: ExamDevice
    ) -> ExamTemplate | None:
        """Return the stored template, else the built-in one, else None.

        Answers are kept for 30 seconds in the process; a change made in this
        process applies at once.
        """
        key = (kind, device)
        cached = self._cache.get(key)
        now = time.monotonic()
        if cached is not None and now - cached[0] < _CACHE_SECONDS:
            return cached[1]
        template = await self.store.get(kind, device) or builtin_template(kind, device)
        self._cache[key] = (now, template)
        return template

    async def list_all(self) -> list[ExamTemplate | None]:
        """Return every (kind, variant) slot: stored, built in, or None."""
        stored = {(t.kind, t.variant): t for t in await self.store.list_all()}
        return [
            stored.get((kind, device)) or builtin_template(kind, device)
            for kind in sorted(EXAM_TEMPLATE_KINDS)
            for device in sorted(EXAM_DEVICES)
        ]

    async def get(self, kind: ExamTemplateKind, device: ExamDevice) -> ExamTemplate:
        """Return the effective template (ExamTemplateNotFoundError if none)."""
        template = await self.store.get(kind, device) or builtin_template(kind, device)
        if template is None:
            raise ExamTemplateNotFoundError(params={"kind": kind, "variant": device})
        return template

    async def put(
        self,
        actor: Actor,
        kind: ExamTemplateKind,
        device: ExamDevice,
        source: str,
        params_schema: list[dict[str, Any]],
    ) -> ExamTemplate:
        """Check and store a template (ExamTemplateInvalidError with the line)."""
        schema = parse_params_schema(params_schema)
        compile_template(source)
        stored = await self.store.put(
            kind,
            device,
            source,
            [param.model_dump(mode="json") for param in schema],
            actor.user_id,
        )
        self._cache.pop((kind, device), None)
        return stored

    async def delete(self, kind: ExamTemplateKind, device: ExamDevice) -> None:
        """Delete a stored template; the built-in one (if any) applies again."""
        if not await self.store.delete(kind, device):
            raise ExamTemplateNotFoundError(params={"kind": kind, "variant": device})
        self._cache.pop((kind, device), None)

    async def schemas(
        self, kind: ExamTemplateKind
    ) -> dict[ExamDevice, list[TemplateParam] | None]:
        """Return the parameter schema of the kind's template on each device."""
        result: dict[ExamDevice, list[TemplateParam] | None] = {}
        for device in ("desktop", "mobile"):
            template = await self.resolve(kind, device)
            result[device] = template.params_schema if template else None
        return result

    async def check_blocks(self, blocks: Iterable[object]) -> None:
        """Check the parameter values of every exam block being saved.

        A block of a kind without any template keeps its values unchecked. A
        name must be a parameter of the desktop or the mobile template, and its
        value must fit every template that has the parameter.

        Raises:
            ExamParamsInvalidError: An unknown name or a value of the wrong type.
        """
        for block in blocks:
            if not isinstance(block, ExamBlock) or not block.template_params:
                continue
            schemas = [s for s in (await self.schemas(block.kind)).values() if s]
            if not schemas:
                continue
            known = {param.name for schema in schemas for param in schema}
            for name in block.template_params:
                if name not in known:
                    raise ExamParamsInvalidError(
                        params={"name": name, "reason": "unknown"}
                    )
            for schema in schemas:
                names = {param.name for param in schema}
                check_block_params(
                    schema,
                    {k: v for k, v in block.template_params.items() if k in names},
                )

    def preview(
        self,
        kind: ExamTemplateKind,
        device: ExamDevice,
        source: str,
        params_schema: list[dict[str, Any]],
        params: dict[str, Any],
        *,
        question_type: SampleType = "single",
        with_passage: bool = False,
        lang: str = "en",
    ) -> ExamFrame:
        """Render an unsaved template with a sample question.

        Raises:
            ExamTemplateInvalidError: Syntax or parameter schema errors.
            ExamParamsInvalidError: ``params`` do not fit the schema.
        """
        schema = parse_params_schema(params_schema)
        template = compile_template(source)
        values = resolve_params(schema, check_block_params(schema, params))
        question = _sample_question(question_type)
        block = ExamBlock(
            id="sample",
            title=f"{kind.upper()} practice test",
            kind=kind,
            sections=[
                ExamSection(
                    id="s1",
                    title="Section 1",
                    modules=[
                        ExamModule(id="m1", title="Module 1", questions=[question])
                    ],
                )
            ],
        )
        context = _context(
            block,
            block.sections[0],
            block.sections[0].modules[0],
            question.id,
            device,
            values,
            lang,
            passage=_SAMPLE_PASSAGE if with_passage else "",
        )
        try:
            html = render_question(
                template,
                context,
                parent_origin=self.admin_origin,
                assets_origin=self.lms_origin,
            )
        except ExamRenderError as exc:
            raise ExamParamsInvalidError(
                params={"reason": "render", "detail": str(exc)},
                support_details=str(exc),
            ) from exc
        return ExamFrame(html, _nested(values))


_SAMPLE_PASSAGE: Final = (
    "<p>The city council voted to convert the old rail yard into a public park. "
    "Supporters argued that green space would raise nearby property values; "
    "critics worried about the cost of cleaning the contaminated soil.</p>"
)


def _sample_question(question_type: SampleType) -> Question:
    """Return a sample question of the type for previews."""
    if question_type in ("single", "multiple"):
        return Question(
            id="q1",
            type=question_type,
            prompt="Which choice best states the main purpose of the text?",
            options=[
                Option(id="a", text="To describe a disagreement about a decision"),
                Option(id="b", text="To explain how soil is cleaned"),
                Option(id="c", text="To argue that parks raise property values"),
                Option(id="d", text="To criticize the city council"),
            ],
        )
    prompt = {
        "number": "If $3x + 5 = 20$, what is the value of $x$?",
        "text": "Write the word that best completes the sentence.",
        "free": "Explain, in a few sentences, how the critics see the plan.",
    }[question_type]
    return Question(id="q1", type=question_type, prompt=prompt)


def _context(
    block: ExamBlock,
    section: ExamSection,
    module: ExamModule,
    question_id: str,
    device: ExamDevice,
    params: dict[str, ParamValue],
    lang: str,
    passage: str = "",
    position: int | None = None,
) -> dict[str, Any]:
    """Return the template context of one question of a module.

    ``position`` (1-based, from the player's run order) replaces the authored
    number when the exam shuffles questions; it only labels the question.
    """
    order = list(variant_of(module).question_ids)
    rendered = render_questions(as_test(module), [question_id], {})[0]
    index = order.index(question_id) + 1
    if position is not None and 1 <= position <= len(order):
        index = position
    return question_context(
        kind=block.kind,
        title=block.title,
        section={"id": section.id, "title": section.title},
        module={
            "id": module.id,
            "title": module.title,
            "time_limit_sec": module.time_limit_sec,
        },
        question=rendered,
        index=index,
        total=len(order),
        params=params,
        device=device,
        passage=passage or rendered.get("passage") or "",
        lang=lang,
    )


class ExamFrameLinks:
    """Signs and checks the URL of one question's frame."""

    def __init__(self, key: bytes, clock: Clock) -> None:
        """Store the signing key and the clock."""
        self.key = key
        self.clock = clock

    def _signature(
        self,
        course_id: UUID,
        step_id: UUID,
        revision_id: UUID,
        block_id: str,
        question_id: str,
        device: str,
        expires: int,
        position: int | None,
    ) -> str:
        message = "|".join(
            (
                "exam",
                str(course_id),
                str(step_id),
                str(revision_id),
                block_id,
                question_id,
                device,
                str(expires),
                "" if position is None else str(position),
            )
        )
        digest = hmac.new(self.key, message.encode(), hashlib.sha256).digest()[:18]
        return base64.urlsafe_b64encode(digest).decode().rstrip("=")

    def url(
        self,
        course_id: UUID,
        step_id: UUID,
        revision_id: UUID,
        block_id: str,
        question_id: str,
        device: ExamDevice,
        position: int | None = None,
    ) -> str:
        """Return the signed path of the question's frame on the device.

        Every parameter but the page language is signed, ``position`` (the run's
        1-based number) included, so the learner cannot edit the URL.
        """
        expires = int(self.clock.now().timestamp()) + EXAM_FRAME_SECONDS
        sig = self._signature(
            course_id,
            step_id,
            revision_id,
            block_id,
            question_id,
            device,
            expires,
            position,
        )
        number = f"&n={position}" if position is not None else ""
        return (
            f"{EXAM_RENDER_PATH}/{course_id}/{step_id}/"
            f"{quote(block_id, safe='')}/{quote(question_id, safe='')}"
            f"?device={device}&rev={revision_id}&exp={expires}&sig={sig}{number}"
        )

    def verify(
        self,
        course_id: UUID,
        step_id: UUID,
        revision_id: UUID,
        block_id: str,
        question_id: str,
        device: str,
        expires: int,
        sig: str,
        position: int | None = None,
    ) -> bool:
        """Return whether the signature is valid and not expired."""
        if expires < int(self.clock.now().timestamp()):
            return False
        expected = self._signature(
            course_id,
            step_id,
            revision_id,
            block_id,
            question_id,
            device,
            expires,
            position,
        )
        return hmac.compare_digest(sig, expected)


class ExamFrames:
    """Adds the signed frame URLs of a module's questions to the exam view."""

    def __init__(self, templates: ExamTemplateService, links: ExamFrameLinks) -> None:
        """Store the template service and the URL signer."""
        self.templates = templates
        self.links = links

    async def for_module(
        self,
        course_id: UUID,
        step_id: UUID,
        revision_id: UUID,
        block: ExamBlock,
        question_ids: list[str],
    ) -> list[LearningExamQuestionFrameView]:
        """Return the URLs per question; empty when the kind has no template."""
        devices = [
            device
            for device in ("desktop", "mobile")
            if await self.templates.resolve(block.kind, device) is not None
        ]
        if not devices:
            return []

        def url(question_id: str, device: ExamDevice, position: int) -> str | None:
            if device not in devices:
                return None
            return self.links.url(
                course_id,
                step_id,
                revision_id,
                block.id,
                question_id,
                device,
                position,
            )

        return [
            LearningExamQuestionFrameView(
                question_id=qid,
                desktop_url=url(qid, "desktop", number),
                mobile_url=url(qid, "mobile", number),
            )
            for number, qid in enumerate(question_ids, 1)
        ]


class ExamFrameNotFoundError(LookupError):
    """Bad or expired signature, or no such exam, question or template."""


class RenderExamQuestion:
    """Serves the frame of one exam question (the signed URL is the access)."""

    def __init__(
        self,
        uow_factory: UowFactory,
        templates: ExamTemplateService,
        links: ExamFrameLinks,
    ) -> None:
        """Store collaborators."""
        self.uow_factory = uow_factory
        self.templates = templates
        self.links = links

    async def execute(
        self,
        course_id: UUID,
        step_id: UUID,
        block_id: str,
        question_id: str,
        *,
        device: str,
        revision_id: UUID,
        expires: int,
        sig: str,
        lang: str = "en",
        position: int | None = None,
    ) -> ExamFrame:
        """Return the frame document.

        Raises:
            ExamFrameNotFoundError: Bad signature, unknown exam or question, or no
                template of the exam kind for the device.
        """
        if device not in EXAM_DEVICES or not self.links.verify(
            course_id,
            step_id,
            revision_id,
            block_id,
            question_id,
            device,
            expires,
            sig,
            position,
        ):
            raise ExamFrameNotFoundError(question_id)
        try:
            async with self.uow_factory() as uow:
                revision = await load_revision(uow, revision_id)
        except StepNotFoundError as exc:
            raise ExamFrameNotFoundError(question_id) from exc
        if revision.step_id != step_id:
            raise ExamFrameNotFoundError(question_id)
        block, section, module = _locate(revision.content.blocks, block_id, question_id)
        typed_device: ExamDevice = "mobile" if device == "mobile" else "desktop"
        template = await self.templates.resolve(block.kind, typed_device)
        if template is None:
            raise ExamFrameNotFoundError(question_id)
        params = resolve_params(template.params_schema, block.template_params)
        origin = self.templates.lms_origin
        try:
            compiled = compile_template(template.source)
            context = _context(
                block,
                section,
                module,
                question_id,
                typed_device,
                params,
                lang,
                position=position,
            )
            html = render_question(compiled, context, parent_origin=origin)
        except Exception as exc:  # noqa: BLE001 - the player shows its own view
            log.warning(
                "exam_template_render_failed",
                kind=block.kind,
                device=device,
                error=str(exc)[:300],
            )
            return ExamFrame(
                fallback_document(question_id=question_id, parent_origin=origin),
                [],
                fallback=True,
            )
        return ExamFrame(html, _nested(params))


def _locate(
    blocks: list[Any], block_id: str, question_id: str
) -> tuple[ExamBlock, ExamSection, ExamModule]:
    """Return the exam block, section and module holding the question."""
    for block in blocks:
        if not isinstance(block, ExamBlock) or block.id != block_id:
            continue
        for section in block.sections:
            for module in section.modules:
                if any(q.id == question_id for q in module.questions):
                    return block, section, module
    raise ExamFrameNotFoundError(question_id)
