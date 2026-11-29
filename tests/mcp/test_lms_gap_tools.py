"""upload_asset packages, delete_section, the badge tools, question blocks."""

import base64
import dataclasses
import io
import json
import zipfile
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

from app.modules.lms.application.authoring.views import (
    H5PPackageView,
    HtmlWidgetFileView,
    HtmlWidgetPackageView,
)
from app.modules.lms.application.badges import (
    BadgeInput,
    BadgeListView,
    BadgeView,
)
from app.shared.actor import Actor, Role
from app.shared.base_error import ForbiddenError
from tests.fakes.lms.mcp_idempotency import MemoryIdempotency
from tests.mcp.conftest import World
from tests.mcp.helpers import call, data_of, text_of

import pytest

COURSE = UUID(int=0xC0)
OTHER = UUID(int=0xC1)
STEP = UUID(int=0x5E)
SCOPES = ("lms.courses.read", "lms.courses.write", "lms.modules.write")
DESIGN = {"icon": "star", "shape": "circle", "color": "#336699"}
BADGE = {
    "name": {"en": "Ace", "ru": "Ас", "uz": "As"},
    "design": DESIGN,
    "rule": {"event": "course_completed"},
}


class Authoring:
    """AuthoringServices subset; only `editors` have `edit` on the course."""

    def __init__(self) -> None:
        self.editors: set[UUID] = set()
        self.calls: list[tuple[str, Any]] = []
        outer = self

        class Widget:
            async def execute(
                self, actor: Actor, course_id: UUID, data: bytes, filename: str
            ) -> HtmlWidgetPackageView:
                outer.check(actor)
                outer.calls.append(("html_widget", filename))
                return HtmlWidgetPackageView(
                    package_id=str(uuid4()),
                    files=[
                        HtmlWidgetFileView(
                            path="index.html",
                            byte_size=len(data),
                            content_type="text/html",
                        )
                    ],
                    file_count=1,
                    byte_size=len(data),
                )

        class H5P:
            async def execute(
                self, actor: Actor, course_id: UUID, data: bytes
            ) -> H5PPackageView:
                outer.check(actor)
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    meta = json.loads(archive.read("h5p.json"))
                outer.calls.append(("h5p", meta["mainLibrary"]))
                return H5PPackageView(
                    package_id=str(uuid4()),
                    title=meta["title"],
                    main_library=meta["mainLibrary"],
                    files=len(archive.namelist()),
                    byte_size=len(data),
                )

        class Questions:
            async def add_blocks_from_questions(
                self,
                actor: Actor,
                course_id: UUID,
                step_id: UUID,
                items: Any,
                position: int | None,
            ) -> dict[str, Any]:
                outer.check(actor)
                outer.calls.append(("questions", (step_id, list(items), position)))
                return {"id": "t1", "type": "test", "questions": len(items)}

        self.upload_html_widget = Widget()
        self.upload_h5p = H5P()
        self.question_blocks = Questions()

    def check(self, actor: Actor) -> None:
        if actor.user_id not in self.editors:
            raise ForbiddenError()


class Badges:
    """BadgeService and BadgeAuthoringServices over a dict; editors only."""

    def __init__(self) -> None:
        self.editors: set[UUID] = set()
        self.items: dict[UUID, BadgeView] = {}
        outer = self

        class Draft:
            async def execute(
                self, actor: Actor, course_id: UUID, prompt: str
            ) -> SimpleNamespace:
                outer.check(actor)
                return SimpleNamespace(
                    template="course_completed",
                    params={},
                    rule={"event": "course_completed"},
                    name={"en": prompt},
                    description={},
                )

        class Templates:
            def execute(self, _: None) -> list[SimpleNamespace]:
                param = SimpleNamespace(name="pct", min=1, max=100, default=90)
                return [SimpleNamespace(code="top", params=[param], scope="course")]

        self.draft = Draft()
        self.templates = Templates()

    def check(self, actor: Actor) -> None:
        if actor.user_id not in self.editors:
            raise ForbiddenError()

    async def list_course(self, actor: Actor, course_id: UUID) -> BadgeListView:
        self.check(actor)
        return BadgeListView(show_locked=True, items=list(self.items.values()))

    async def create(
        self, actor: Actor, course_id: UUID, body: BadgeInput
    ) -> BadgeView:
        self.check(actor)
        view = BadgeView(
            id=uuid4(),
            course_id=course_id,
            name=body.name,
            description=body.description,
            design=body.design,
            rule=body.rule,
            awarded_count=0,
            created_at=datetime(2026, 11, 29, tzinfo=UTC),
        )
        self.items[view.id] = view
        return view

    async def update(
        self, actor: Actor, course_id: UUID, badge_id: UUID, body: BadgeInput
    ) -> BadgeView:
        self.check(actor)
        view = self.items[badge_id].model_copy(update={"name": body.name})
        self.items[badge_id] = view
        return view

    async def delete(self, actor: Actor, course_id: UUID, badge_id: UUID) -> None:
        self.check(actor)
        del self.items[badge_id]


@pytest.fixture
def wired(world: World) -> World:
    world.authoring = Authoring()  # type: ignore[attr-defined]
    world.badges = Badges()  # type: ignore[attr-defined]
    store = MemoryIdempotency()
    original = world.deps

    def deps(**kwargs: Any) -> Any:
        return dataclasses.replace(
            original(**kwargs),
            lms_idempotency=store,
            lms_translations=world.authoring,  # type: ignore[attr-defined]
            lms_badges=world.badges,  # type: ignore[attr-defined]
            lms_badge_authoring=world.badges,  # type: ignore[attr-defined]
        )

    world.deps = deps  # type: ignore[method-assign]
    return world


def _editor(world: World, *scopes: str, **kwargs: Any) -> tuple[str, Actor]:
    token, actor = world.connector_token("lms", *(scopes or SCOPES), **kwargs)
    world.authoring.editors.add(actor.user_id)  # type: ignore[attr-defined]
    world.badges.editors.add(actor.user_id)  # type: ignore[attr-defined]
    return token, actor


def _h5p(main_library: str) -> str:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        meta = {"title": "Clip", "mainLibrary": main_library}
        archive.writestr("h5p.json", json.dumps(meta))
        archive.writestr("content/content.json", "{}")
    return base64.b64encode(buffer.getvalue()).decode()


async def test_upload_html_widget_returns_an_html_upload_block(wired: World) -> None:
    token, _ = _editor(wired)
    html = base64.b64encode(b"<!doctype html><p>hi</p>").decode()
    async with wired.session("lms", token) as session:
        first = data_of(
            await call(
                session,
                "upload_asset",
                course_id=str(COURSE),
                kind="html_widget",
                content_b64=html,
                filename="index.html",
                idempotency_key="key-widget-001",
            )
        )
        replay = data_of(
            await call(
                session,
                "upload_asset",
                course_id=str(COURSE),
                kind="html_widget",
                content_b64=html,
                filename="index.html",
                idempotency_key="key-widget-001",
            )
        )
    assert first["block"] == {
        "type": "html",
        "source": "upload",
        "package_id": first["package_id"],
    }
    assert replay["replayed"] is True and replay["package_id"] == first["package_id"]
    calls = wired.authoring.calls  # type: ignore[attr-defined]
    assert calls == [("html_widget", "index.html")]
    assert wired.files.files == {}


@pytest.mark.parametrize("library", ["H5P.Blanks 1.14", "H5P.InteractiveVideo 1.27"])
async def test_upload_h5p_returns_an_h5p_block(wired: World, library: str) -> None:
    token, _ = _editor(wired)
    async with wired.session("lms", token) as session:
        result = data_of(
            await call(
                session,
                "upload_asset",
                course_id=str(COURSE),
                kind="h5p",
                content_b64=_h5p(library),
                filename="clip.h5p",
            )
        )
    assert result["main_library"] == library
    assert result["block"] == {
        "type": "h5p",
        "package_id": result["package_id"],
        "main_library": library,
        "title": "Clip",
    }


async def test_upload_package_without_edit_is_refused(wired: World) -> None:
    token, _ = wired.connector_token("lms", *SCOPES)  # not an editor of the course
    async with wired.session("lms", token) as session:
        result = await call(
            session,
            "upload_asset",
            course_id=str(COURSE),
            kind="h5p",
            content_b64=_h5p("H5P.InteractiveVideo 1.27"),
            filename="clip.h5p",
        )
    assert result.isError
    assert wired.authoring.calls == []  # type: ignore[attr-defined]


async def test_delete_section_removes_it_for_the_allowed_course_only(
    wired: World,
) -> None:
    token, actor = _editor(wired, *SCOPES, f"course:{COURSE}")
    async with wired.session("lms", token) as session:
        ok = await call(
            session, "delete_section", course_id=str(COURSE), section_id="s1"
        )
        refused = await call(
            session, "delete_section", course_id=str(OTHER), section_id="s1"
        )
    assert not ok.isError, text_of(ok)
    [recorded] = wired.lms_commands.calls
    assert recorded.name == "delete_module" and recorded.actor == actor
    assert recorded.args == (COURSE, "s1")
    assert refused.isError and "limited to other courses" in text_of(refused)


async def test_delete_section_needs_the_modules_scope(wired: World) -> None:
    token, _ = _editor(wired, "lms.courses.read", "lms.courses.write")
    async with wired.session("lms", token) as session:
        result = await call(
            session, "delete_section", course_id=str(COURSE), section_id="s1"
        )
    assert result.isError and "insufficient_scope" in text_of(result)
    assert wired.lms_commands.calls == []


async def test_badge_tools_draft_create_update_list_delete(wired: World) -> None:
    token, _ = _editor(wired)
    course = str(COURSE)
    async with wired.session("lms", token) as session:
        templates = data_of(await call(session, "list_badge_templates"))
        draft = data_of(
            await call(session, "draft_course_badge", course_id=course, prompt="Ace")
        )
        created = data_of(
            await call(session, "create_course_badge", course_id=course, badge=BADGE)
        )
        renamed = {**BADGE, "name": {"en": "Star", "ru": "", "uz": ""}}
        updated = data_of(
            await call(
                session,
                "update_course_badge",
                course_id=course,
                badge_id=created["id"],
                badge=renamed,
            )
        )
        listed = data_of(await call(session, "list_course_badges", course_id=course))
        deleted = data_of(
            await call(
                session, "delete_course_badge", course_id=course, badge_id=created["id"]
            )
        )
    assert templates["items"][0]["params"][0]["name"] == "pct"
    assert draft["rule"] == {"event": "course_completed"}
    assert created["replayed"] is False
    assert updated["name"]["en"] == "Star"
    assert [b["id"] for b in listed["items"]] == [created["id"]]
    assert deleted["deleted"] is True
    assert wired.badges.items == {}  # type: ignore[attr-defined]


async def test_badge_tools_refuse_a_non_editor(wired: World) -> None:
    token, _ = wired.connector_token("lms", *SCOPES)
    course = str(COURSE)
    async with wired.session("lms", token) as session:
        listed = await call(session, "list_course_badges", course_id=course)
        draft = await call(session, "draft_course_badge", course_id=course, prompt="x")
        created = await call(
            session, "create_course_badge", course_id=course, badge=BADGE
        )
    assert listed.isError and draft.isError and created.isError
    assert wired.badges.items == {}  # type: ignore[attr-defined]


async def test_add_question_blocks_from_bank_adds_one_test_block(
    wired: World,
) -> None:
    token, _ = _editor(wired)
    questions = [
        {"question": "2+2?", "answer": "4", "options": ["4", "5"]},
        {"question": "Capital?", "answer": "Tashkent", "explanation": "Uzbekistan"},
    ]
    async with wired.session("lms", token) as session:
        result = data_of(
            await call(
                session,
                "add_question_blocks_from_bank",
                course_id=str(COURSE),
                step_id=str(STEP),
                questions=questions,
                position=0,
            )
        )
    assert result["type"] == "test" and result["questions"] == 2
    calls = wired.authoring.calls  # type: ignore[attr-defined]
    [(name, (step_id, items, position))] = calls
    assert name == "questions" and step_id == STEP and position == 0
    assert items[0].options == ("4", "5")
    assert items[1].explanation == "Uzbekistan"


async def test_add_question_blocks_from_bank_refuses_students(wired: World) -> None:
    token, _ = _editor(wired, roles=(Role.STUDENT,))
    async with wired.session("lms", token) as session:
        result = await call(
            session,
            "add_question_blocks_from_bank",
            course_id=str(COURSE),
            step_id=str(STEP),
            questions=[{"question": "q", "answer": "a"}],
        )
    assert result.isError
    assert wired.authoring.calls == []  # type: ignore[attr-defined]
