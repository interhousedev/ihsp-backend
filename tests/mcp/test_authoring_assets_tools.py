"""upload_asset, set_code_tests, set_video_checkpoints and the translation tools."""

import base64
import dataclasses
from typing import Any
from uuid import UUID

from app.modules.lms.application.authoring.translations import (
    TranslationFieldView,
    TranslationsView,
)
from app.shared.actor import Actor
from app.shared.contracts.files import FilePurpose
from tests.fakes.lms.mcp_idempotency import MemoryIdempotency
from tests.mcp.conftest import World
from tests.mcp.helpers import call, data_of, text_of

import pytest

COURSE = UUID(int=0xC0)
STEP = UUID(int=0x5E)
SCOPES = ("lms.courses.read", "lms.courses.write", "lms.modules.write")


class FakeTranslations:
    """get/save use cases over a dict, in the real view shape."""

    def __init__(self) -> None:
        self.texts: dict[tuple[str, str], str] = {}
        outer = self

        class Get:
            async def execute(
                self,
                actor: Actor,
                course_id: UUID,
                lang: str,
                step_id: UUID | None = None,
            ) -> TranslationsView:
                return outer.view(lang)

        class Save:
            async def execute(
                self, actor: Actor, course_id: UUID, lang: str, items: Any
            ) -> TranslationsView:
                for key, text in items:
                    outer.texts[(lang, key.field_path)] = text
                return outer.view(lang)

        self.get_translations = Get()
        self.save_translations = Save()

    def view(self, lang: str) -> TranslationsView:
        text = self.texts.get((lang, "title"))
        return TranslationsView(
            source_lang="en",
            languages=["en", "uz", "ru"],
            fields=[
                TranslationFieldView(
                    entity_kind="course",
                    entity_id=str(COURSE),
                    field_path="title",
                    source="Algebra",
                    text=text,
                    status="current" if text else "missing",
                    review="reviewed" if text else None,
                    origin="human" if text else None,
                )
            ],
        )


@pytest.fixture
def wired(world: World) -> World:
    store = MemoryIdempotency()
    translations = FakeTranslations()
    original = world.deps

    def deps(**kwargs: Any) -> Any:
        return dataclasses.replace(
            original(**kwargs), lms_idempotency=store, lms_translations=translations
        )

    world.deps = deps  # type: ignore[method-assign]
    steps = world.lms_queries.steps
    steps[STEP] = {
        "step_id": str(STEP),
        "course_id": str(COURSE),
        "content": {
            "title": "L",
            "blocks": [
                {"id": "code1", "type": "code", "runtime": "c", "tests": []},
                {"id": "vid1", "type": "interactive_video", "interactions": []},
            ],
        },
    }
    counter = iter(range(1000))

    async def update_block(
        actor: Actor, step_id: UUID, block_id: str, block: dict[str, Any]
    ) -> dict[str, Any]:
        for item in [*block.get("tests", []), *block.get("interactions", [])]:
            if not item.get("id"):
                item["id"] = f"n{next(counter)}"
        blocks = steps[step_id]["content"]["blocks"]
        steps[step_id]["content"]["blocks"] = [
            block if b["id"] == block_id else b for b in blocks
        ]
        world.lms_ops.calls.append(block_id)  # type: ignore[arg-type]
        return {"step_id": str(step_id), "blocks": steps[step_id]["content"]["blocks"]}

    world.lms_ops.update_block = update_block  # type: ignore[method-assign]

    async def download_url(file_id: UUID, **_: Any) -> str:
        return f"https://files.example/{file_id}"

    world.files.download_url = download_url  # type: ignore[attr-defined]
    return world


def _block(world: World, block_id: str) -> dict[str, Any]:
    blocks = world.lms_queries.steps[STEP]["content"]["blocks"]
    return next(b for b in blocks if b["id"] == block_id)


async def test_caption_upload_then_a_required_checkpoint(wired: World) -> None:
    token, _ = wired.connector_token("lms", *SCOPES)
    vtt = base64.b64encode(b"WEBVTT\n\n00:00.000 --> 00:02.000\nSalom\n").decode()
    async with wired.session("lms", token) as session:
        bad = await call(
            session,
            "upload_asset",
            course_id=str(COURSE),
            kind="caption",
            content_b64=vtt,
            filename="subs.srt",
        )
        up = data_of(
            await call(
                session,
                "upload_asset",
                course_id=str(COURSE),
                kind="caption",
                content_b64=vtt,
                filename="uz.vtt",
            )
        )
        args = {
            "step_id": str(STEP),
            "block_id": "vid1",
            "interactions": [
                {
                    "at_sec": 5,
                    "kind": "question",
                    "text": "2+2?",
                    "required": True,
                    "options": [{"text": "4", "correct": True}, {"text": "5"}],
                }
            ],
            "captions": [
                {"lang": "uz", "label": "O'zbekcha", "file_id": up["file_id"]}
            ],
        }
        first = await call(session, "set_video_checkpoints", **args)
        again = await call(session, "set_video_checkpoints", **args)
    assert bad.isError and "vtt" in text_of(bad)
    stored = wired.files.files[UUID(up["file_id"])]
    assert stored.purpose == FilePurpose.LMS_CAPTIONS
    assert up["url"].endswith(up["file_id"])
    assert not first.isError and not again.isError, text_of(first)
    block = _block(wired, "vid1")
    assert len(block["interactions"]) == 1
    question = block["interactions"][0]
    assert question["required"] is True and question["id"] == "n0"
    assert block["captions"][0]["file_id"] == up["file_id"]


async def test_upload_asset_replay_returns_the_same_file(wired: World) -> None:
    token, _ = wired.connector_token("lms", *SCOPES)
    vtt = base64.b64encode(b"WEBVTT\n\n00:00.000 --> 00:02.000\nSalom\n").decode()
    args = {
        "course_id": str(COURSE),
        "kind": "caption",
        "content_b64": vtt,
        "filename": "uz.vtt",
        "idempotency_key": "key-asset-0001",
    }
    async with wired.session("lms", token) as session:
        first = data_of(await call(session, "upload_asset", **args))
        replay = data_of(await call(session, "upload_asset", **args))
        conflict = await call(session, "upload_asset", **{**args, "filename": "ru.vtt"})
    assert first["replayed"] is False and replay["replayed"] is True
    assert replay["file_id"] == first["file_id"]
    assert conflict.isError
    assert len(wired.files.files) == 1
    checks = [c for c in wired.lms_ops.calls if c.name == "settings"]
    assert len(checks) == 3  # edit access is checked on every call, replays too


async def test_update_settings_passes_languages(wired: World) -> None:
    token, _ = wired.connector_token("lms", *SCOPES)
    async with wired.session("lms", token) as session:
        result = await call(
            session,
            "update_settings",
            course_id=str(COURSE),
            language="uz",
            languages=["ru", "en"],
        )
    assert not result.isError, text_of(result)
    logged = [c for c in wired.lms_ops.calls if c.name == "update_settings"]
    assert logged[-1].args == (COURSE, None, None, False, "uz", ["ru", "en"])


async def test_set_code_tests_replays_without_duplicates(wired: World) -> None:
    token, _ = wired.connector_token("lms", *SCOPES)
    tests = [
        {"name": "sum", "stdin": "1 2\n", "expected_stdout": "3\n"},
        {"name": "hidden", "stdin": "5 5\n", "expected_stdout": "10\n", "hidden": True},
    ]
    async with wired.session("lms", token) as session:
        first = data_of(
            await call(
                session,
                "set_code_tests",
                step_id=str(STEP),
                block_id="code1",
                tests=tests,
                idempotency_key="key-code-0001",
            )
        )
        replay = data_of(
            await call(
                session,
                "set_code_tests",
                step_id=str(STEP),
                block_id="code1",
                tests=tests,
                idempotency_key="key-code-0001",
            )
        )
        conflict = await call(
            session,
            "set_code_tests",
            step_id=str(STEP),
            block_id="code1",
            tests=tests[:1],
            idempotency_key="key-code-0001",
        )
        rerun = data_of(
            await call(
                session,
                "set_code_tests",
                step_id=str(STEP),
                block_id="code1",
                tests=tests,
            )
        )
    assert first["replayed"] is False and replay["replayed"] is True
    assert conflict.isError
    assert rerun["replayed"] is False
    saved = _block(wired, "code1")["tests"]
    assert [t["id"] for t in saved] == ["n0", "n1"]  # ids kept, no duplicates
    assert wired.lms_ops.calls.count("code1") == 2  # type: ignore[arg-type]


async def test_save_uz_ru_then_get_is_current(wired: World) -> None:
    token, _ = wired.connector_token("lms", *SCOPES)
    async with wired.session("lms", token) as session:
        for lang, text in (("uz", "Algebra (uz)"), ("ru", "Алгебра")):
            saved = await call(
                session,
                "save_translations",
                course_id=str(COURSE),
                lang=lang,
                items=[
                    {
                        "entity_kind": "course",
                        "entity_id": str(COURSE),
                        "field_path": "title",
                        "text": text,
                    }
                ],
            )
            assert not saved.isError, text_of(saved)
        got = data_of(
            await call(session, "get_translations", course_id=str(COURSE), lang="ru")
        )
    field = got["fields"][0]
    assert field["status"] == "current" and field["text"] == "Алгебра"
