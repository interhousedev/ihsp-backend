"""Exam templates over HTTP: admin auth and CRUD, and the signed render route."""

from collections.abc import Callable
from types import SimpleNamespace, TracebackType
from typing import Any
from uuid import UUID, uuid4

from app.interfaces.http.dependencies import get_actor
from app.interfaces.http.v1.lms_exam_templates import ROUTERS
from app.modules.lms.application.exam_templates import (
    ExamFrameLinks,
    ExamTemplateService,
    RenderExamQuestion,
)
from app.modules.lms.domain.learning.entities import RevisionData
from app.modules.lms.domain.step_content import (
    ExamBlock,
    ExamModule,
    ExamSection,
    Option,
    Question,
    StepContent,
)
from app.modules.lms.infrastructure.exam_template_store import MemoryExamTemplateStore
from app.settings import Settings
from app.shared.actor import Actor, Role
from tests.conftest import HttpClientFactory
from tests.fakes.clock import FixedClock

import pytest
import pytest_asyncio
from httpx import AsyncClient

COURSE, STEP, REV = uuid4(), uuid4(), uuid4()
SECRET_EXPLANATION = "zz-secret-explanation"


class _Revisions:
    def __init__(self, revision: RevisionData) -> None:
        self.revision = revision

    async def get(self, revision_id: UUID) -> RevisionData | None:
        return self.revision if revision_id == self.revision.id else None


class _Uow:
    def __init__(self, revision: RevisionData) -> None:
        self.revisions = _Revisions(revision)

    async def __aenter__(self) -> "_Uow":
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None


def _revision() -> RevisionData:
    question = Question(
        id="q1",
        type="single",
        prompt="Pick the right one: $x^2$",
        explanation=SECRET_EXPLANATION,
        options=[
            Option(id="a", text="Wrong", correct=False),
            Option(id="b", text="Right", correct=True),
        ],
    )
    block = ExamBlock(
        id="exam1",
        kind="sat",
        title="SAT",
        sections=[
            ExamSection(id="s1", modules=[ExamModule(id="m1", questions=[question])])
        ],
    )
    return RevisionData(
        id=REV,
        step_id=STEP,
        kind="lesson",
        content=StepContent(title="Exam", blocks=[block]),
    )


@pytest.fixture
def links(clock: FixedClock) -> ExamFrameLinks:
    """The URL signer on the fixed clock."""
    return ExamFrameLinks(b"test-exam-key", clock)


@pytest.fixture
def caller(make_actor: Callable[..., Actor]) -> dict[str, Actor]:
    """The actor of the next request."""
    return {"actor": make_actor(Role.ADMIN)}


@pytest_asyncio.fixture
async def client(
    http_client: HttpClientFactory, links: ExamFrameLinks, caller: dict[str, Actor]
) -> AsyncClient:
    """The exam template routes on in-memory stores."""
    service = ExamTemplateService(
        MemoryExamTemplateStore(),
        lms_origin="http://lms.test",
        admin_origin="http://admin.test",
    )
    revision = _revision()
    render = RenderExamQuestion(
        lambda: _Uow(revision), service, links  # type: ignore[arg-type]
    )
    result: AsyncClient = await http_client(
        ROUTERS,
        {get_actor: lambda: caller["actor"]},
        lms=SimpleNamespace(exam_templates=service, exam_render=render),
    )
    return result


async def test_admin_crud_and_auth(
    client: AsyncClient, caller: dict[str, Actor], make_actor: Callable[..., Actor]
) -> None:
    base = "/v1/lms/admin/exam-templates"
    listed = await client.get(base)
    assert listed.status_code == 200
    assert {(t["kind"], t["variant"]) for t in listed.json()} >= {("sat", "mobile")}
    assert (await client.get(f"{base}/custom/desktop")).status_code == 404

    bad = await client.put(f"{base}/ap/desktop", json={"source": "a\n{% if %}"})
    assert bad.status_code == 422

    body: dict[str, Any] = {"source": "<p>{{ question.text_html }}</p>"}
    saved = await client.put(f"{base}/ap/desktop", json=body)
    assert saved.status_code == 200 and saved.json()["builtin"] is False
    assert (await client.delete(f"{base}/ap/desktop")).status_code == 204
    again = await client.get(f"{base}/ap/desktop")
    assert again.json()["builtin"] is True

    preview = await client.post(f"{base}/sat/mobile/preview", json=body)
    assert preview.status_code == 200 and "<p>Which choice" in preview.json()["html"]

    caller["actor"] = make_actor(Role.TEACHER)
    assert (await client.get(base)).status_code == 403
    assert (await client.put(f"{base}/ap/desktop", json=body)).status_code == 403
    schema = await client.get("/v1/lms/exam-templates/sat/params-schema")
    assert schema.status_code == 200
    assert "show_desmos" in {p["name"] for p in schema.json()}

    caller["actor"] = make_actor(Role.STUDENT)
    assert (
        await client.get("/v1/lms/exam-templates/sat/params-schema")
    ).status_code == 403


async def test_render_route_signature(
    client: AsyncClient,
    links: ExamFrameLinks,
    clock: FixedClock,
    settings: Settings,
) -> None:
    url = links.url(COURSE, STEP, REV, "exam1", "q1", "desktop")
    ok = await client.get(url)
    assert ok.status_code == 200
    assert ok.headers["content-type"].startswith("text/html")
    csp = ok.headers["content-security-policy"]
    assert "sandbox allow-scripts" in csp and "https://www.desmos.com" in csp
    assert f"frame-ancestors {settings.urls.lms.rstrip('/')};" in csp
    html = ok.text
    assert "Pick the right one" in html and "ihsp-exam-answer" in html
    assert SECRET_EXPLANATION not in html and "correct" not in html.lower()

    tampered = url.replace("q1?", "q2?")
    assert (await client.get(tampered)).status_code == 404
    bad_sig = url[: url.index("sig=") + 4] + "AAAAAAAAAAAAAAAAAAAAAAAA"
    assert (await client.get(bad_sig)).status_code == 404

    clock.advance(hours=7)
    expired = await client.get(url)
    assert expired.status_code == 404
    assert "sandbox" in expired.headers["content-security-policy"]


async def test_render_route_loads_katex_for_math(
    client: AsyncClient, links: ExamFrameLinks, settings: Settings
) -> None:
    url = links.url(COURSE, STEP, REV, "exam1", "q1", "desktop")
    ok = await client.get(url)
    assert ok.status_code == 200
    # the document loads the LMS copy (the service's LMS origin), the CSP allows it
    assert '<script src="http://lms.test/katex/katex.min.js"></script>' in ok.text
    katex = f"{settings.urls.lms.rstrip('/')}/katex/"
    assert 'class="math-inline">x^2</span>' in ok.text
    csp = ok.headers["content-security-policy"]
    assert f"script-src 'unsafe-inline' {katex}" in csp
    assert f"font-src data: {katex};" in csp


async def test_render_route_rejects_tampered_params(
    client: AsyncClient, links: ExamFrameLinks
) -> None:
    url = links.url(COURSE, STEP, REV, "exam1", "q1", "desktop", 3)
    assert url.endswith("&n=3")
    assert (await client.get(url)).status_code == 200
    # the learner edits the question number, the device, the expiry or drops one
    for tampered in (
        url.replace("&n=3", "&n=1"),
        url.replace("&n=3", ""),
        url.replace("device=desktop", "device=mobile"),
        url.replace("&exp=", "&exp=9"),
        url.replace(f"rev={REV}", f"rev={uuid4()}"),
        url.replace("exam1", "exam2"),
    ):
        assert (await client.get(tampered)).status_code == 404, tampered
    # the page language is the only unsigned parameter
    assert (await client.get(f"{url}&lang=ru")).status_code == 200
