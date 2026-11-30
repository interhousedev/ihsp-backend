"""The isolated code sandbox: WASI modules (WAT fixtures) and SQL, with limits."""

import asyncio
import time
from pathlib import Path
from typing import Any

from app.modules.lms.domain.learning.code_grading import (
    GradeSubmissionInvalidError,
    SandboxJob,
    SandboxRun,
    normalize_output,
    output_matches,
    sql_rows,
)
from app.modules.lms.infrastructure.learning.code_sandbox import (
    WasmtimeSandbox,
    WorkerFailedError,
    run_worker,
)
from app.modules.lms.infrastructure.learning.sandbox_worker import split_sql

import pytest
import wasmtime

# Echo standard input to standard output (one read of up to 1 KB).
ECHO = """
(module
  (import "wasi_snapshot_preview1" "fd_read"
    (func $read (param i32 i32 i32 i32) (result i32)))
  (import "wasi_snapshot_preview1" "fd_write"
    (func $write (param i32 i32 i32 i32) (result i32)))
  (memory (export "memory") 1)
  (func (export "_start")
    (i32.store (i32.const 0) (i32.const 64))
    (i32.store (i32.const 4) (i32.const 1024))
    (drop (call $read (i32.const 0) (i32.const 0) (i32.const 1) (i32.const 8)))
    (i32.store (i32.const 4) (i32.load (i32.const 8)))
    (drop (call $write (i32.const 1) (i32.const 0) (i32.const 1) (i32.const 12)))))
"""
LOOP = """
(module
  (import "wasi_snapshot_preview1" "proc_exit" (func (param i32)))
  (memory (export "memory") 1)
  (func (export "_start") (loop (br 0))))
"""
GROW = """
(module
  (import "wasi_snapshot_preview1" "proc_exit" (func $exit (param i32)))
  (memory (export "memory") 1)
  (func (export "_start")
    (loop
      (if (i32.eq (memory.grow (i32.const 16)) (i32.const -1))
        (then (unreachable)))
      (br 0))))
"""
FOREIGN = """
(module
  (import "env" "system" (func (param i32)))
  (memory (export "memory") 1)
  (func (export "_start")))
"""


def _job(runtime: str, **kw: object) -> SandboxJob:
    base: dict[str, object] = {
        "runtime": runtime,
        "source": "",
        "wasm": None,
        "stdin": "",
        "check": "",
        "time_limit_ms": 1000,
        "memory_mb": 16,
    }
    base.update(kw)
    return SandboxJob(**base)  # type: ignore[arg-type]


@pytest.fixture
def sandbox() -> WasmtimeSandbox:
    return WasmtimeSandbox(None)


async def test_c_module_echoes_stdin(sandbox: WasmtimeSandbox) -> None:
    run = await sandbox.run(_job("c", wasm=wasmtime.wat2wasm(ECHO), stdin="42 \n"))
    assert run.error is None
    assert output_matches(run, "42")


def test_sql_compares_result_rows_only() -> None:
    server = SandboxRun(stdout="1|Alice\n2|Bob\n")
    assert output_matches(server, "1 | Alice\n2 | Bob", "sql")
    assert output_matches(server, "id | name\n---+------\n1  | Alice\n2  | Bob", "sql")
    assert not output_matches(server, "1 | Alice", "sql")
    assert not output_matches(server, "1 | Alice\n2 | Bob")
    assert sql_rows("42\n--\n42\n") == "42\n"


def test_sql_null_is_an_empty_cell_on_both_sides() -> None:
    server = SandboxRun(stdout="1|\n")
    assert output_matches(server, "1 | NULL", "sql")
    assert output_matches(server, "id | v\n---+-----\n1  | NULL", "sql")
    assert output_matches(SandboxRun(stdout="1|NULL\n"), "1 |", "sql")


async def test_infinite_loop_hits_time_limit(sandbox: WasmtimeSandbox) -> None:
    run = await sandbox.run(
        _job("cpp", wasm=wasmtime.wat2wasm(LOOP), time_limit_ms=200)
    )
    assert run.error == "time_limit"


async def test_memory_cap(sandbox: WasmtimeSandbox) -> None:
    run = await sandbox.run(_job("c", wasm=wasmtime.wat2wasm(GROW), memory_mb=8))
    assert run.error == "memory_limit"


async def test_foreign_imports_and_garbage_are_rejected(
    sandbox: WasmtimeSandbox,
) -> None:
    with pytest.raises(GradeSubmissionInvalidError):
        await sandbox.run(_job("c", wasm=wasmtime.wat2wasm(FOREIGN)))
    with pytest.raises(GradeSubmissionInvalidError):
        await sandbox.run(_job("c", wasm=b"\0asm garbage"))


async def test_sql_outputs_rows_like_the_shell(sandbox: WasmtimeSandbox) -> None:
    run = await sandbox.run(
        _job(
            "sql",
            stdin="CREATE TABLE t(a, b); INSERT INTO t VALUES (1, 'x;y'), (2, NULL);",
            source="SELECT a, b FROM t ORDER BY a;",
        )
    )
    assert run.error is None
    assert run.stdout == "1|x;y\n2|\n"


async def test_sql_denies_attach_pragma_and_extensions(
    sandbox: WasmtimeSandbox,
) -> None:
    for source in (
        "ATTACH DATABASE '/tmp/x.db' AS x;",
        "PRAGMA max_page_count = 1000000;",
        "SELECT load_extension('x');",
    ):
        run = await sandbox.run(_job("sql", source=source))
        assert run.error == "runtime_error", source


async def test_sql_runaway_query_hits_time_limit(sandbox: WasmtimeSandbox) -> None:
    source = (
        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) "
        "SELECT count(*) FROM n;"
    )
    run = await sandbox.run(_job("sql", source=source, time_limit_ms=200))
    assert run.error == "time_limit"


async def test_python_without_installed_runtime_is_unavailable(
    sandbox: WasmtimeSandbox,
) -> None:
    from app.modules.lms.domain.learning.code_grading import (
        GradeRuntimeUnavailableError,
    )

    with pytest.raises(GradeRuntimeUnavailableError):
        await sandbox.run(_job("python", source="print(1)"))


def test_output_normalization_and_sql_split() -> None:
    assert normalize_output("a  \r\nb\t\n\n") == "a\nb"
    assert split_sql("SELECT ';'; SELECT 2") == ["SELECT ';'", "SELECT 2"]


HOG = """
import sys
sys.stdin.buffer.read()
hoard = []
while True:
    hoard.append(bytearray(8 * 1024 * 1024))
    hoard = hoard[-64:]
"""


async def _ticks_while(task: "asyncio.Future[Any]") -> int:
    """Count 10 ms event-loop ticks until ``task`` finishes."""
    ticks = 0
    while not task.done():
        await asyncio.sleep(0.01)
        ticks += 1
    return ticks


async def test_hog_worker_is_killed_at_wall_deadline(tmp_path: Path) -> None:
    script = tmp_path / "hog.py"
    script.write_text(HOG)
    started = time.monotonic()
    task = asyncio.ensure_future(
        run_worker({"op": "hog"}, wall_seconds=1.0, script=script)
    )
    ticks = await _ticks_while(task)
    with pytest.raises(WorkerFailedError) as failure:
        await task
    assert failure.value.reason == "time_limit"
    assert time.monotonic() - started < 5
    assert ticks >= 50  # the event loop kept serving other coroutines


async def test_sql_heap_hog_is_contained_and_loop_responsive(
    sandbox: WasmtimeSandbox,
) -> None:
    source = (
        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n "
        "LIMIT 50000000) SELECT i FROM n ORDER BY randomblob(64) LIMIT 1;"
    )
    task = asyncio.ensure_future(
        sandbox.run(_job("sql", source=source, memory_mb=8, time_limit_ms=3000))
    )
    ticks = await _ticks_while(task)
    run = await task
    assert run.error in {"memory_limit", "time_limit"}
    assert ticks > 0


async def test_learner_module_compiles_once_per_submission(
    sandbox: WasmtimeSandbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = 0
    compile_ = sandbox._compile

    async def counting(*args: Any, **kwargs: Any) -> str | None:
        nonlocal calls
        calls += 1
        return await compile_(*args, **kwargs)

    monkeypatch.setattr(sandbox, "_compile", counting)
    wasm = wasmtime.wat2wasm(ECHO)
    for stdin in ("1", "2", "3"):
        run = await sandbox.run(_job("c", wasm=wasm, stdin=stdin))
        assert run.stdout.strip() == stdin
    assert calls == 1
