"""Exam templates: admin management, the authors' parameter schema, the frames.

Admin (ADMIN, LMS_ADMIN, SU): ``GET /v1/lms/admin/exam-templates``,
``GET/PUT/DELETE /v1/lms/admin/exam-templates/{kind}/{variant}`` and
``POST .../{kind}/{variant}/preview``. Authors: ``GET
/v1/lms/exam-templates/{kind}/params-schema``. Learners' frames: ``GET
/v1/lms/exam-render/{course_id}/{step_id}/{block_id}/{question_id}`` (signed URL,
no cookie; sandboxed HTML).
"""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from app.bootstrap.container import Container
from app.interfaces.http.dependencies import get_container, require_roles
from app.modules.lms.application.exam_templates import (
    ExamFrame,
    ExamFrameNotFoundError,
    ExamTemplateService,
    RenderExamQuestion,
    SampleType,
)
from app.modules.lms.domain.exam_render import KATEX_PATH
from app.modules.lms.domain.exam_templates import (
    ExamDevice,
    ExamTemplate,
    ExamTemplateKind,
    ExamTemplateNotFoundError,
    TemplateParam,
)
from app.settings import Settings
from app.shared.actor import Actor, Role

from fastapi import APIRouter, Depends, Query
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

admin_router = APIRouter(
    prefix="/v1/lms/admin/exam-templates", tags=["lms-exam-templates"]
)
public_router = APIRouter(prefix="/v1/lms", tags=["lms-exam-templates"])

_admin = require_roles(Role.ADMIN, Role.LMS_ADMIN, Role.SU)
_editor = require_roles(
    Role.TEACHER,
    Role.LMS_CREATOR,
    Role.LMS_PARTNER,
    Role.LMS_ADMIN,
    Role.ADMIN,
    Role.SU,
)


def _service(container: Container) -> ExamTemplateService:
    service = container.lms.exam_templates
    if service is None:
        raise ExamTemplateNotFoundError(support_details="exam templates not wired")
    return service


class ExamTemplateResponse(BaseModel):
    """The effective template of one exam kind and device."""

    kind: ExamTemplateKind
    variant: ExamDevice
    source: str
    params_schema: list[TemplateParam]
    builtin: bool
    updated_at: datetime | None = None

    @classmethod
    def of(cls, t: ExamTemplate) -> "ExamTemplateResponse":
        """Convert the domain object."""
        return cls(
            kind=t.kind,
            variant=t.variant,
            source=t.source,
            params_schema=list(t.params_schema),
            builtin=t.builtin,
            updated_at=t.updated_at,
        )


class ExamTemplateUpsert(BaseModel):
    """A new template source and its parameters."""

    source: str = Field(max_length=200_000)
    params_schema: list[dict[str, Any]] = Field(default_factory=list, max_length=32)


class ExamTemplatePreviewRequest(ExamTemplateUpsert):
    """An unsaved template rendered with a sample question."""

    params: dict[str, bool | str | float] = Field(default_factory=dict)
    question_type: SampleType = "single"
    with_passage: bool = False
    lang: Literal["uz", "ru", "en"] = "en"


class ExamTemplatePreviewResponse(BaseModel):
    """The rendered preview (for an iframe ``srcdoc`` with ``sandbox``)."""

    html: str
    frames: list[str]


@admin_router.get("", response_model=list[ExamTemplateResponse])
async def list_exam_templates(
    _: Annotated[Actor, Depends(_admin)],
    container: Annotated[Container, Depends(get_container)],
) -> list[ExamTemplateResponse]:
    """List the effective template of every kind and device (built-ins too)."""
    items = await _service(container).list_all()
    return [ExamTemplateResponse.of(t) for t in items if t is not None]


@admin_router.get("/{kind}/{variant}", response_model=ExamTemplateResponse)
async def get_exam_template(
    kind: ExamTemplateKind,
    variant: ExamDevice,
    _: Annotated[Actor, Depends(_admin)],
    container: Annotated[Container, Depends(get_container)],
) -> ExamTemplateResponse:
    """Return the stored template, else the built-in one (404 when none)."""
    return ExamTemplateResponse.of(await _service(container).get(kind, variant))


@admin_router.put("/{kind}/{variant}", response_model=ExamTemplateResponse)
async def put_exam_template(
    kind: ExamTemplateKind,
    variant: ExamDevice,
    body: ExamTemplateUpsert,
    actor: Annotated[Actor, Depends(_admin)],
    container: Annotated[Container, Depends(get_container)],
) -> ExamTemplateResponse:
    """Check (422 with the line of a syntax error) and store a template."""
    stored = await _service(container).put(
        actor, kind, variant, body.source, body.params_schema
    )
    return ExamTemplateResponse.of(stored)


@admin_router.delete("/{kind}/{variant}", status_code=204)
async def delete_exam_template(
    kind: ExamTemplateKind,
    variant: ExamDevice,
    _: Annotated[Actor, Depends(_admin)],
    container: Annotated[Container, Depends(get_container)],
) -> Response:
    """Delete the stored template; the built-in one applies again."""
    await _service(container).delete(kind, variant)
    return Response(status_code=204)


@admin_router.post(
    "/{kind}/{variant}/preview", response_model=ExamTemplatePreviewResponse
)
async def preview_exam_template(
    kind: ExamTemplateKind,
    variant: ExamDevice,
    body: ExamTemplatePreviewRequest,
    _: Annotated[Actor, Depends(_admin)],
    container: Annotated[Container, Depends(get_container)],
) -> ExamTemplatePreviewResponse:
    """Render an unsaved template with a sample question."""
    frame = _service(container).preview(
        kind,
        variant,
        body.source,
        body.params_schema,
        dict(body.params),
        question_type=body.question_type,
        with_passage=body.with_passage,
        lang=body.lang,
    )
    return ExamTemplatePreviewResponse(html=frame.html, frames=frame.frames)


@public_router.get(
    "/exam-templates/{kind}/params-schema", response_model=list[TemplateParam]
)
async def exam_template_params_schema(
    kind: ExamTemplateKind,
    _: Annotated[Actor, Depends(_editor)],
    container: Annotated[Container, Depends(get_container)],
) -> list[TemplateParam]:
    """The parameters an exam block of the kind may set (desktop and mobile)."""
    schemas = await _service(container).schemas(kind)
    seen: dict[str, TemplateParam] = {}
    for schema in schemas.values():
        for param in schema or []:
            seen.setdefault(param.name, param)
    return list(seen.values())


def frame_policy(settings: Settings, frames: list[str]) -> str:
    """Return the CSP of an exam frame: sandboxed, inline only, LMS-framed.

    The LMS's own KaTeX copy (script, style and fonts under ``/katex/``) is the
    only outside asset besides the template's nested frames.
    """
    lms = settings.urls.lms.rstrip("/")
    katex = f"{lms}{KATEX_PATH}/"
    nested = " ".join(frames)
    return (
        "sandbox allow-scripts; "
        "default-src 'none'; "
        f"script-src 'unsafe-inline' {katex}{' ' + nested if nested else ''}; "
        f"style-src 'unsafe-inline' {katex}; "
        "img-src 'self' https: data:; "
        f"font-src data: {katex}; "
        "connect-src 'none'; "
        "form-action 'none'; "
        f"frame-src {nested or chr(39) + 'none' + chr(39)}; "
        f"frame-ancestors {lms}; "
        "base-uri 'none'"
    )


def _headers(settings: Settings, frames: list[str]) -> dict[str, str]:
    return {
        "Content-Security-Policy": frame_policy(settings, frames),
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store",
    }


@public_router.get(
    "/exam-render/{course_id}/{step_id}/{block_id}/{question_id}",
    response_class=HTMLResponse,
    responses={404: {"description": "Bad or expired signature, or no template"}},
)
async def render_exam_question(
    course_id: UUID,
    step_id: UUID,
    block_id: str,
    question_id: str,
    container: Annotated[Container, Depends(get_container)],
    device: Annotated[str, Query(max_length=16)],
    rev: UUID,
    exp: int,
    sig: Annotated[str, Query(max_length=64)],
    lang: Annotated[str, Query(max_length=8)] = "en",
    n: Annotated[int | None, Query(ge=1, le=1000)] = None,
) -> Response:
    """Serve one question rendered by the exam template (signed, no cookie)."""
    settings = container.settings
    use_case: RenderExamQuestion | None = container.lms.exam_render
    try:
        if use_case is None:
            raise ExamFrameNotFoundError(question_id)
        frame: ExamFrame = await use_case.execute(
            course_id,
            step_id,
            block_id,
            question_id,
            device=device,
            revision_id=rev,
            expires=exp,
            sig=sig,
            lang=lang,
            position=n,
        )
    except ExamFrameNotFoundError:
        return Response(
            "Not found",
            status_code=404,
            headers=_headers(settings, []),
            media_type="text/plain",
        )
    return HTMLResponse(frame.html, headers=_headers(settings, frame.frames))
