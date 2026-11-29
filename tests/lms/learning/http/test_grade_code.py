"""Isolated server grading of a code block: score, non-disclosure, access, route."""

import asyncio
import base64
from typing import Any

from app.modules.lms.application.learning.grade_code import GradeSlots
from app.modules.lms.application.learning.views import LearningCodeBlockView
from app.modules.lms.domain.learning.code_grading import (
    GradeBusyError,
    SandboxJob,
    SandboxRun,
)
from app.modules.lms.domain.learning.errors import (
    BlockNotFoundError,
    NotEnrolledError,
)
from app.modules.lms.domain.step_content import CodeBlock, CodeTest
from app.modules.lms.wiring_learning import LearningServices
from app.settings import Settings
from app.shared.actor import Actor
from tests.lms.learning.builders import SeededCourse, content, seed_course

import pytest
import wasmtime
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

SECRET_SETUP = (
    "CREATE TABLE t(a); INSERT INTO t VALUES (1), (2), (4), (5), (6);"
    "CREATE TABLE s(v); INSERT INTO s VALUES ('hidden-secret-row');"
)
LOOP = """
(module
  (import "wasi_snapshot_preview1" "proc_exit" (func (param i32)))
  (memory (export "memory") 1)
  (func (export "_start") (loop (br 0))))
"""


async def _course(maker: async_sessionmaker[AsyncSession]) -> SeededCourse:
    sql: Any = CodeBlock(
        id="q",
        runtime="sql",
        graded=True,
        grading="isolated",
        tests=[
            CodeTest(
                id="open",
                stdin="CREATE TABLE t(a); INSERT INTO t VALUES (1), (2);",
                code="SELECT count(*) FROM t;",
                expected_stdout="3",
            ),
            CodeTest(
                id="secret",
                stdin=SECRET_SETUP,
                code="SELECT count(*) FROM t; SELECT v FROM s;",
                expected_stdout="6\nhidden-secret-row",
                hidden=True,
            ),
        ],
    )
    c: Any = CodeBlock(
        id="c",
        runtime="c",
        graded=True,
        grading="isolated",
        time_limit_ms=1000,
        tests=[CodeTest(id="t", expected_stdout="ok", hidden=True)],
    )
    browser: Any = CodeBlock(id="b", runtime="sql", graded=True)
    return await seed_course(maker, steps=[("s", content("Code", sql, c, browser))])


async def test_grade_scores_and_hides_private_tests(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
) -> None:
    course = await _course(maker)
    step_id = course.step("s").step_id
    grade = learning.grade_code.execute
    with pytest.raises(NotEnrolledError):
        await grade(student, step_id, "q", "SELECT 1;", None)
    await learning.enroll_in_course.execute(student, course.id)

    source = "INSERT INTO t VALUES (3);"
    view = await grade(student, step_id, "q", source, None)
    assert (view.passed, view.total, view.score) == (2, 2, 100.0)
    dumped = view.model_dump_json()
    assert "hidden-secret-row" not in dumped
    hidden = next(r for r in view.results if r.test_id == "secret")
    assert hidden.hidden and hidden.stdout is None
    visible = next(r for r in view.results if r.test_id == "open")
    assert visible.passed and visible.stdout == "3\n"

    # A failing program does not leak the hidden test's output either.
    leak = await grade(student, step_id, "q", "SELECT v FROM s;", None)
    assert "hidden-secret-row" not in leak.model_dump_json()

    stored = await learning.get_step_view.execute(student, course.id, step_id)
    block = next(b for b in stored.blocks if b.id == "q")
    assert isinstance(block, LearningCodeBlockView)
    assert block.result is not None and block.result.score == view.score
    # Server grading is verified and earns the block's point; the browser block
    # earns none, and the browser may not self-report for an isolated block.
    assert block.result.verified is True
    assert (stored.points_total, stored.points_earned) == (2.0, 1.0)
    with pytest.raises(BlockNotFoundError):
        await learning.record_widget_result.execute(
            student, course.id, step_id, "q", 100.0, True
        )
    await learning.record_widget_result.execute(
        student, course.id, step_id, "b", 100.0, True
    )
    after = await learning.get_step_view.execute(student, course.id, step_id)
    assert after.points_earned == 1.0

    with pytest.raises(BlockNotFoundError):
        await grade(student, step_id, "b", "SELECT 1;", None)


async def test_c_module_infinite_loop_fails_on_time(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
) -> None:
    course = await _course(maker)
    step_id = course.step("s").step_id
    await learning.enroll_in_course.execute(student, course.id)
    wasm = base64.b64encode(wasmtime.wat2wasm(LOOP)).decode()
    view = await learning.grade_code.execute(student, step_id, "c", None, wasm)
    assert view.passed == 0 and view.results[0].error == "time_limit"


async def test_grade_route(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    client: AsyncClient,
    caller: dict[str, Actor],
    student: Actor,
) -> None:
    course = await _course(maker)
    step_id = course.step("s").step_id
    url = f"/v1/lms/learning/steps/{step_id}/blocks/q/grade"
    caller["actor"] = student
    assert (await client.post(url, json={"source": "SELECT 1;"})).status_code == 403
    await learning.enroll_in_course.execute(student, course.id)

    ok = await client.post(url, json={"source": "INSERT INTO t VALUES (3);"})
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["total"] == 2 and body["passed"] == 2 and body["score"] == 100.0
    assert "hidden-secret-row" not in ok.text
    assert "no-store" in ok.headers["cache-control"]

    big = base64.b64encode(b"\0" * (8 * 1024 * 1024 + 1)).decode()
    c_url = f"/v1/lms/learning/steps/{step_id}/blocks/c/grade"
    assert (await client.post(c_url, json={"wasm_b64": big})).status_code == 413
    bad = await client.post(c_url, json={"wasm_b64": "bm90IHdhc20="})
    assert bad.status_code == 422


async def test_sql_grade_route_accepts_the_browser_table_as_expected(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    client: AsyncClient,
    caller: dict[str, Actor],
    student: Actor,
) -> None:
    """A teacher may paste the browser's table: header, `--+--` line, NULL."""
    block: Any = CodeBlock(
        id="rows",
        runtime="sql",
        graded=True,
        grading="isolated",
        tests=[
            CodeTest(
                id="table",
                stdin="CREATE TABLE p(id, name);",
                code="SELECT id, name FROM p ORDER BY id;",
                expected_stdout="id | name\n---+------\n1  | Alice\n2  | NULL",
            ),
            CodeTest(
                id="wrong",
                stdin="CREATE TABLE p(id, name);",
                code="SELECT id, name FROM p ORDER BY id;",
                expected_stdout="1 | Bob\n2 | NULL",
            ),
        ],
    )
    course = await seed_course(maker, steps=[("s", content("Code", block))])
    await learning.enroll_in_course.execute(student, course.id)
    caller["actor"] = student
    url = f"/v1/lms/learning/steps/{course.step('s').step_id}/blocks/rows/grade"
    source = "INSERT INTO p VALUES (1, 'Alice'), (2, NULL);"
    response = await client.post(url, json={"source": source})
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["passed"], body["total"], body["score"]) == (1, 2, 50.0)
    passed = {r["test_id"]: r["passed"] for r in body["results"]}
    assert passed == {"table": True, "wrong": False}


async def _enrolled_url(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    caller: dict[str, Actor],
    student: Actor,
) -> str:
    """Enrol the student and return the grade URL of the SQL block."""
    course = await _course(maker)
    await learning.enroll_in_course.execute(student, course.id)
    caller["actor"] = student
    return f"/v1/lms/learning/steps/{course.step('s').step_id}/blocks/q/grade"


async def test_grades_over_the_per_minute_limit_answer_429_with_retry_after(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    client: AsyncClient,
    caller: dict[str, Actor],
    student: Actor,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings.lms, "code_grade_per_minute", 1)
    url = await _enrolled_url(maker, learning, caller, student)
    body = {"source": "INSERT INTO t VALUES (3);"}

    assert (await client.post(url, json=body)).status_code == 200
    limited = await client.post(url, json=body)

    assert limited.status_code == 429
    assert limited.json()["type"] == "common/rate-limited"
    assert 1 <= int(limited.headers["retry-after"]) <= 60


async def test_a_retry_with_the_same_key_replays_the_grade_once(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    client: AsyncClient,
    caller: dict[str, Actor],
    student: Actor,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The replay neither grades nor counts again: a limit of 1 still lets it pass."""
    monkeypatch.setattr(settings.lms, "code_grade_per_minute", 1)
    url = await _enrolled_url(maker, learning, caller, student)
    calls: list[SandboxJob] = []
    real = learning.grade_code.sandbox.run

    async def counted(job: SandboxJob) -> SandboxRun:
        calls.append(job)
        return await real(job)

    monkeypatch.setattr(learning.grade_code.sandbox, "run", counted)
    headers = {"Idempotency-Key": "grade-1"}
    body = {"source": "INSERT INTO t VALUES (3);"}

    first = await client.post(url, json=body, headers=headers)
    retry = await client.post(url, json=body, headers=headers)

    assert first.status_code == retry.status_code == 200
    assert retry.json() == first.json() and first.json()["passed"] == 2
    assert len(calls) == 2  # two tests graded once, not twice
    other = await client.post(url, json=body, headers={"Idempotency-Key": "grade-2"})
    assert other.status_code == 429


async def test_a_full_grading_pool_answers_503_with_retry_after(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    client: AsyncClient,
    caller: dict[str, Actor],
    student: Actor,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = await _enrolled_url(maker, learning, caller, student)
    slots = GradeSlots(1, 0.05)
    monkeypatch.setattr(learning.grade_code, "slots", slots)

    async with slots.admit():
        busy = await client.post(url, json={"source": "INSERT INTO t VALUES (3);"})
    free = await client.post(url, json={"source": "INSERT INTO t VALUES (3);"})

    assert busy.status_code == 503 and busy.json()["type"] == "lms/grade-busy"
    assert busy.headers["retry-after"] == "1"
    assert free.status_code == 200


async def test_grade_slots_queue_briefly_then_refuse() -> None:
    slots = GradeSlots(1, 0.2)
    order: list[str] = []

    async def holder() -> None:
        async with slots.admit():
            order.append("first")
            await asyncio.sleep(0.05)

    async def waiter() -> None:
        async with slots.admit():
            order.append("queued")

    await asyncio.gather(holder(), waiter())
    assert order == ["first", "queued"]

    async with slots.admit():
        with pytest.raises(GradeBusyError) as refused:
            async with slots.admit():
                pass
    assert refused.value.params["retry_after"] == 1
