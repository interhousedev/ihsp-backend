"""Disposable grading worker: one job per process, under OS resource limits.

`WasmtimeSandbox` starts this file as a script (``python -I <this file>``) for
every compile and every run, writes one JSON request to its standard input and
reads one JSON reply from its standard output. The file imports nothing from
the application so the child starts fast and holds no secrets or app state.

Before touching any learner input the worker sets ``RLIMIT_CPU`` and, where the
platform supports it (Linux), ``RLIMIT_AS``; the parent also enforces a wall
deadline and kills the process. Fuel, the epoch deadline, the wasmtime store
limits and the SQLite limits stay in force inside as defence in depth.

Requests (``op``):

- ``compile``: compile ``wasm`` (base64) and write the serialized module to
  ``out``; with ``learner`` true it must be a WASI command importing only WASI.
  Reply ``{"ok": true}`` or ``{"invalid": "<reason>"}``.
- ``wasi``: run the serialized module ``module`` with ``argv`` and ``stdin``.
- ``sql``: run ``stdin``, ``source`` and ``check`` in an in-memory SQLite.

Runs reply ``{"stdout", "error", "detail"}``.
"""

import base64
import json
import math
import os
import resource
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Final

import wasmtime

MIB: Final = 1024 * 1024
EPOCH_TICK_SECONDS: Final = 0.01
FUEL_PER_MS: Final = 10_000_000
"""Fuel per millisecond of the time limit: a backstop well above real speed."""
MAX_SQL_ROWS_LENGTH: Final = 1_000_000
WASI_MODULE: Final = "wasi_snapshot_preview1"

_DENIED_SQL_ACTIONS: Final = frozenset(
    {sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH, sqlite3.SQLITE_PRAGMA}
)
_DENIED_SQL_FUNCTIONS: Final = frozenset(
    {"load_extension", "readfile", "writefile", "fts3_tokenizer"}
)


def make_engine() -> wasmtime.Engine:
    """The engine of every compile and run (serialized modules need the same).

    No large virtual reservations, so the address-space limit can stay tight.
    """
    config = wasmtime.Config()
    config.consume_fuel = True
    config.epoch_interruption = True
    config.max_wasm_stack = 1 * MIB
    config.memory_reservation = 0
    config.memory_guard_size = 64 * 1024
    config.memory_reservation_for_growth = 16 * MIB
    return wasmtime.Engine(config)


def apply_limits(cpu_seconds: int, address_bytes: int | None) -> None:
    """Cap CPU time, address space (where supported), core dumps and file size."""
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))
    _try_limit(resource.RLIMIT_CORE, 0)
    _try_limit(resource.RLIMIT_FSIZE, 512 * MIB)
    if address_bytes is not None:
        # macOS rejects or ignores RLIMIT_AS; there the wall deadline, the store
        # memory cap and SQLite's heap limit remain.
        _try_limit(resource.RLIMIT_AS, address_bytes)


def _try_limit(which: int, value: int) -> None:
    _, hard = resource.getrlimit(which)
    if hard != resource.RLIM_INFINITY:
        value = min(value, hard)
    try:
        resource.setrlimit(which, (value, value))
    except (ValueError, OSError):
        return


class _Capture:
    """Collects a stream up to the output cap."""

    def __init__(self, cap: int) -> None:
        self.cap = cap
        self.data = bytearray()
        self.overflow = False

    def write(self, chunk: bytes) -> int:
        room = self.cap - len(self.data)
        if len(chunk) > room:
            self.overflow = True
            self.data.extend(chunk[: max(room, 0)])
        else:
            self.data.extend(chunk)
        return len(chunk)

    def text(self) -> str:
        return self.data.decode("utf-8", errors="replace")


def _reply(
    stdout: str = "", error: str | None = None, detail: str = ""
) -> dict[str, Any]:
    return {"stdout": stdout, "error": error, "detail": detail}


def compile_module(request: dict[str, Any]) -> dict[str, Any]:
    """Compile and serialize a module; validate a learner module's interface."""
    engine = make_engine()
    data = base64.b64decode(request["wasm"])
    try:
        wasmtime.Module.validate(engine, data)
        module = wasmtime.Module(engine, data)
    except wasmtime.WasmtimeError:
        return {"invalid": "invalid wasm module"}
    if request.get("learner"):
        if any(item.module != WASI_MODULE for item in module.imports):
            return {"invalid": "foreign wasm import"}
        if not any(item.name == "_start" for item in module.exports):
            return {"invalid": "no _start export"}
    out = Path(request["out"])
    fd, tmp = tempfile.mkstemp(dir=out.parent, prefix=".compile-")
    with os.fdopen(fd, "wb") as fh:
        fh.write(module.serialize())
    os.replace(tmp, out)
    return {"ok": True}


def run_wasi(request: dict[str, Any]) -> dict[str, Any]:
    """Run a serialized WASI command once."""
    engine = make_engine()
    module = wasmtime.Module.deserialize_file(engine, request["module"])
    cap = int(request["max_output"])
    stdout, stderr = _Capture(cap), _Capture(cap)
    limit_bytes = int(request["memory_mb"]) * MIB
    time_limit_ms = int(request["time_limit_ms"])
    with tempfile.TemporaryDirectory(prefix="lms-grade-") as tmp:
        stdin_path = Path(tmp) / "stdin"
        stdin_path.write_text(request["stdin"], encoding="utf-8")
        wasi = wasmtime.WasiConfig()
        wasi.argv = request["argv"]
        wasi.stdin_file = str(stdin_path)
        wasi.stdout_custom = stdout.write
        wasi.stderr_custom = stderr.write
        if request.get("python_lib"):
            wasi.env = [["PYTHONHOME", "/"]]
            wasi.preopen_dir(request["python_lib"], "/lib", False)
        store = wasmtime.Store(engine)
        store.set_wasi(wasi)
        store.set_limits(memory_size=limit_bytes, instances=4, memories=2)
        store.set_fuel(time_limit_ms * FUEL_PER_MS)
        ticks = max(1, math.ceil(time_limit_ms / 1000 / EPOCH_TICK_SECONDS))
        linker = wasmtime.Linker(engine)
        linker.define_wasi()
        store.set_epoch_deadline(ticks)
        _start_ticker(engine)
        error, detail = _call_start(store, linker, module, limit_bytes)
    if error is None and (stdout.overflow or stderr.overflow):
        error = "output_limit"
    max_detail = int(request["max_detail"])
    return _reply(
        stdout.text(), error, (stderr.text() or detail)[-max_detail:] if error else ""
    )


def _start_ticker(engine: wasmtime.Engine) -> None:
    """Advance the engine epoch every 10 ms for the life of the process."""

    def loop() -> None:
        while True:
            time.sleep(EPOCH_TICK_SECONDS)
            engine.increment_epoch()

    threading.Thread(target=loop, name="lms-grader-epoch", daemon=True).start()


def _call_start(
    store: wasmtime.Store,
    linker: wasmtime.Linker,
    module: wasmtime.Module,
    limit_bytes: int,
) -> tuple[Any, str]:
    """Instantiate and run ``_start``; map traps to error categories."""
    instance = None
    try:
        instance = linker.instantiate(store, module)
        start = instance.exports(store)["_start"]
        assert isinstance(start, wasmtime.Func)
        start(store)
    except wasmtime.ExitTrap as exc:
        if exc.code == 0:
            return None, ""
        detail = f"exit code {exc.code}"
        return _memory_or(store, instance, limit_bytes, "runtime_error"), detail
    except wasmtime.Trap as exc:
        if exc.trap_code in _TIME_TRAPS:
            return "time_limit", ""
        return _memory_or(store, instance, limit_bytes, "runtime_error"), exc.message
    except wasmtime.WasmtimeError as exc:
        return _host_error(store, instance, limit_bytes, str(exc))
    return None, ""


_TIME_TRAPS: Final = frozenset(
    {wasmtime.TrapCode.INTERRUPT, wasmtime.TrapCode.OUT_OF_FUEL}
)


def _host_error(
    store: wasmtime.Store, instance: Any, limit_bytes: int, text: str
) -> tuple[Any, str]:
    """Map a wasmtime error (not a plain trap) to an error category."""
    if "fuel" in text or "interrupt" in text:
        return "time_limit", ""
    if instance is None and ("memory" in text or "limit" in text):
        return "memory_limit", ""
    return _memory_or(store, instance, limit_bytes, "runtime_error"), text


def _memory_or(
    store: wasmtime.Store, instance: Any, limit_bytes: int, other: str
) -> str:
    """Return ``memory_limit`` when the failed run had hit the memory cap."""
    if instance is None:
        return other
    memory = instance.exports(store).get("memory")
    if isinstance(memory, wasmtime.Memory):
        if memory.data_len(store) + max(MIB, limit_bytes // 16) > limit_bytes:
            return "memory_limit"
    return other


def run_sql(request: dict[str, Any]) -> dict[str, Any]:
    """Run SQL: the test input as setup, the learner's SQL, then the test query.

    Output is the rows of every statement that returns rows, columns separated
    by ``|`` and NULL as an empty value (the sqlite3 shell's list mode).
    """
    memory_mb = int(request["memory_mb"])
    max_detail = int(request["max_detail"])
    deadline = time.monotonic() + int(request["time_limit_ms"]) / 1000
    out = _Capture(int(request["max_output"]))
    conn = sqlite3.connect(":memory:", isolation_level=None)
    try:
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
        conn.execute(f"PRAGMA max_page_count = {memory_mb * MIB // page_size}")
        conn.execute(f"PRAGMA hard_heap_limit = {memory_mb * MIB}")
        conn.execute("PRAGMA temp_store = MEMORY")
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_SQL_ROWS_LENGTH)
        conn.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
        conn.set_authorizer(_sql_authorizer)
        conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        scripts = (request["stdin"], request["source"], request["check"])
        if not _sql_scripts(conn, scripts, out):
            return _reply(out.text(), "output_limit")
    except sqlite3.OperationalError as exc:
        text = str(exc)
        if time.monotonic() > deadline or "interrupted" in text:
            return _reply(out.text(), "time_limit")
        if "full" in text or "out of memory" in text:
            return _reply(out.text(), "memory_limit", text[:max_detail])
        return _reply(out.text(), "runtime_error", text[:max_detail])
    except MemoryError:
        return _reply(out.text(), "memory_limit")
    except (sqlite3.Error, OverflowError) as exc:
        return _reply(out.text(), "runtime_error", str(exc)[:max_detail])
    finally:
        conn.close()
    return _reply(out.text())


def _sql_scripts(
    conn: sqlite3.Connection, scripts: tuple[str, ...], out: _Capture
) -> bool:
    """Run the scripts in order, printing rows; False once the output cap is hit."""
    for script in scripts:
        for statement in split_sql(script):
            for row in conn.execute(statement):
                out.write(("|".join(_sql_cell(v) for v in row) + "\n").encode())
                if out.overflow:
                    return False
    return True


def _sql_authorizer(
    action: int, arg1: str | None, arg2: str | None, _db: str | None, _t: str | None
) -> int:
    """Deny ATTACH, DETACH, PRAGMA and extension or file functions."""
    if action in _DENIED_SQL_ACTIONS:
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() in (
        _DENIED_SQL_FUNCTIONS
    ):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def _sql_cell(value: object) -> str:
    """Format one value like the sqlite3 shell."""
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def split_sql(script: str) -> list[str]:
    """Split a script into complete statements (semicolons inside strings kept)."""
    statements: list[str] = []
    current = ""
    for piece in script.split(";"):
        current = f"{current};{piece}" if current else piece
        if sqlite3.complete_statement(current + ";"):
            if current.strip():
                statements.append(current.strip())
            current = ""
    if current.strip():
        statements.append(current.strip())
    return statements


_OPS: Final = {"compile": compile_module, "wasi": run_wasi, "sql": run_sql}


def main() -> None:
    """Read one request, apply its limits, run it and print the reply."""
    request = json.loads(sys.stdin.buffer.read())
    limits = request["limits"]
    apply_limits(int(limits["cpu_seconds"]), limits.get("address_bytes"))
    try:
        reply = _OPS[request["op"]](request)
    except MemoryError:
        reply = _reply(error="memory_limit")
    sys.stdout.write(json.dumps(reply))
    sys.stdout.flush()


if __name__ == "__main__":
    main()
