"""The isolated code sandbox: WASI modules under wasmtime, SQL in in-memory SQLite.

Learner input never touches this process: every compile and every run happens
in a fresh worker process (`sandbox_worker`) with ``RLIMIT_CPU``, ``RLIMIT_AS``
(on Linux), no inherited environment and a wall deadline after which the
parent kills it. Inside, each run gets a fresh store with fuel, an epoch
deadline and a memory cap; WASI gets the program as arguments, the test input
as standard input and nothing else: no environment (CPython gets only
``PYTHONHOME``), no network, no host files except CPython's standard library,
preopened read-only. Standard output and error are captured up to 64 KB.

A semaphore bounds the workers; a job waits for a slot before anything of it is
compiled or run. A learner module is compiled once per submission (cached by
content hash) and runtimes once per version; runs load the serialized module.
"""

import asyncio
import base64
import hashlib
import json
import os
import shutil
import signal
import sys
import tempfile
from collections import OrderedDict
from importlib.metadata import version as package_version
from pathlib import Path, PurePosixPath
from typing import Any, Final

from app.modules.lms.domain.learning.code_grading import (
    MAX_DETAIL_CHARS,
    MAX_OUTPUT_BYTES,
    GradeRuntimeUnavailableError,
    GradeSubmissionInvalidError,
    RunError,
    SandboxJob,
    SandboxRun,
    build_program,
)
from app.modules.lms.infrastructure.learning import sandbox_worker
from app.modules.lms.ports.runtime_assets import RuntimeAssetReader

PYTHON_RUNTIME: Final = "cpython-wasi"
PYTHON_ENTRY: Final = "python.wasm"
QUICKJS_RUNTIME: Final = "quickjs-wasi"
QUICKJS_ENTRY: Final = "qjs-wasi.wasm"
MIB: Final = 1024 * 1024
WORKER_SCRIPT: Final = Path(sandbox_worker.__file__)
WORKER_BASE_BYTES: Final = 1024 * MIB
"""Address space of the worker beyond the job's memory: interpreter, wasmtime, code."""
STARTUP_GRACE_SECONDS: Final = 5.0
"""Wall time allowed beyond the job's time limit for process start and teardown."""
LEARNER_COMPILE_SECONDS: Final = 20
RUNTIME_COMPILE_SECONDS: Final = 120
LEARNER_CACHE_ENTRIES: Final = 32
_WORKER_ENV: Final = {"MALLOC_ARENA_MAX": "2", "LANG": "C.UTF-8"}


class WorkerFailedError(Exception):
    """The worker died, was killed or answered nothing usable."""

    def __init__(self, reason: RunError) -> None:
        """Keep the error category the failure maps to."""
        super().__init__(reason)
        self.reason: RunError = reason


async def run_worker(
    request: dict[str, Any],
    *,
    wall_seconds: float,
    script: Path = WORKER_SCRIPT,
) -> dict[str, Any]:
    """Run one request in a fresh worker process; kill it at ``wall_seconds``.

    Raises:
        WorkerFailedError: ``time_limit`` (wall deadline or CPU limit),
            ``memory_limit`` (killed, typically by the address-space limit or
            the OOM killer) or ``runtime_error``.
    """
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        str(script),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env=_WORKER_ENV,
        cwd=tempfile.gettempdir(),
        start_new_session=True,
    )
    try:
        out, _ = await asyncio.wait_for(
            proc.communicate(json.dumps(request).encode()), wall_seconds
        )
    except TimeoutError as exc:
        raise WorkerFailedError("time_limit") from exc
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if proc.returncode == 0:
        try:
            reply: dict[str, Any] = json.loads(out)
            return reply
        except ValueError:
            pass
    if proc.returncode == -signal.SIGXCPU:
        raise WorkerFailedError("time_limit")
    if proc.returncode in {-signal.SIGKILL, -signal.SIGABRT, -signal.SIGSEGV}:
        # The OOM killer, or an allocation failure under the address-space limit.
        raise WorkerFailedError("memory_limit")
    raise WorkerFailedError("runtime_error")


class WasmtimeSandbox:
    """Runs learner programs in disposable workers: implements `CodeSandbox`."""

    def __init__(
        self,
        assets: RuntimeAssetReader | None,
        *,
        concurrency: int = 2,
        cache_dir: Path | None = None,
    ) -> None:
        """Set up the slots and caches; runtimes load lazily from ``assets``."""
        self.assets = assets
        self.slots = asyncio.Semaphore(concurrency)
        self.cache_dir = cache_dir or Path(tempfile.gettempdir()) / "ihsp-lms-runtimes"
        self.engine_tag = _safe_segment(package_version("wasmtime"))
        self.modules: dict[str, tuple[str, Path]] = {}
        self.stdlib_dirs: dict[str, Path] = {}
        self.learner: OrderedDict[str, Path | str] = OrderedDict()
        self.learner_dir: Path | None = None
        self.load_lock = asyncio.Lock()

    async def run(self, job: SandboxJob) -> SandboxRun:
        """Run one job in a worker process under the job's limits."""
        if job.runtime not in {"sql", "c", "cpp", "python", "javascript"}:
            raise GradeSubmissionInvalidError(support_details="runtime not isolated")
        if job.runtime in {"c", "cpp"} and not job.wasm:
            raise GradeSubmissionInvalidError(support_details="wasm is required")
        lib: Path | None = None
        if job.runtime == "python":
            module, version = await self._runtime_module(PYTHON_RUNTIME, PYTHON_ENTRY)
            lib = await self._python_stdlib(version)
        elif job.runtime == "javascript":
            module, _ = await self._runtime_module(QUICKJS_RUNTIME, QUICKJS_ENTRY)
        async with self.slots:
            if job.runtime == "sql":
                return await self._run(job, {"op": "sql", "source": job.source})
            if job.runtime in {"c", "cpp"}:
                assert job.wasm is not None
                module = await self._learner_module(job.wasm)
                argv = ["main"]
            elif job.runtime == "python":
                program = build_program(job.source, job.check)
                argv = ["python", "-I", "-S", "-c", program]
            else:
                argv = ["qjs", "--std", "-e", build_program(job.source, job.check)]
            request = {
                "op": "wasi",
                "module": str(module),
                "argv": argv,
                "python_lib": str(lib) if lib else None,
            }
            return await self._run(job, request)

    async def _run(self, job: SandboxJob, request: dict[str, Any]) -> SandboxRun:
        """Send a run request with the job's limits; map a killed worker."""
        seconds = job.time_limit_ms / 1000
        request |= {
            "stdin": job.stdin,
            "check": job.check,
            "time_limit_ms": job.time_limit_ms,
            "memory_mb": job.memory_mb,
            "max_output": MAX_OUTPUT_BYTES,
            "max_detail": MAX_DETAIL_CHARS,
            "limits": {
                "cpu_seconds": int(seconds) + 2,
                "address_bytes": WORKER_BASE_BYTES + job.memory_mb * MIB,
            },
        }
        try:
            reply = await run_worker(
                request, wall_seconds=seconds + STARTUP_GRACE_SECONDS
            )
        except WorkerFailedError as exc:
            return SandboxRun(stdout="", error=exc.reason, detail="")
        return SandboxRun(
            stdout=str(reply.get("stdout", "")),
            error=reply.get("error"),
            detail=str(reply.get("detail", "")),
        )

    async def _compile(
        self, wasm: bytes, out: Path, *, learner: bool, seconds: int
    ) -> str | None:
        """Compile ``wasm`` to ``out`` in a worker; return the rejection reason."""
        request = {
            "op": "compile",
            "wasm": base64.b64encode(wasm).decode("ascii"),
            "out": str(out),
            "learner": learner,
            "limits": {
                "cpu_seconds": seconds,
                "address_bytes": (
                    2 * WORKER_BASE_BYTES + 16 * len(wasm) if learner else None
                ),
            },
        }
        try:
            reply = await run_worker(request, wall_seconds=seconds + 5)
        except WorkerFailedError as exc:
            return f"wasm module rejected: {exc.reason}"
        if reply.get("ok"):
            return None
        return str(reply.get("invalid") or "invalid wasm module")

    async def _learner_module(self, wasm: bytes) -> Path:
        """Return the compiled learner module, compiling it once per content."""
        key = hashlib.sha256(wasm).hexdigest()
        cached = self.learner.get(key)
        if cached is None:
            if self.learner_dir is None:
                self.learner_dir = Path(
                    tempfile.mkdtemp(prefix="learner-", dir=_ensure_dir(self.cache_dir))
                )
            out = self.learner_dir / f"{key}.cwasm"
            reason = await self._compile(
                wasm, out, learner=True, seconds=LEARNER_COMPILE_SECONDS
            )
            cached = out if reason is None else reason
            self.learner[key] = cached
            while len(self.learner) > LEARNER_CACHE_ENTRIES:
                _, old = self.learner.popitem(last=False)
                if isinstance(old, Path):
                    old.unlink(missing_ok=True)
        self.learner.move_to_end(key)
        if isinstance(cached, str):
            raise GradeSubmissionInvalidError(support_details=cached)
        return cached

    async def _runtime_module(self, runtime: str, entry: str) -> tuple[Path, str]:
        """Return the compiled active runtime module (compiled once per version)."""
        if self.assets is None:
            raise GradeRuntimeUnavailableError(params={"runtime": runtime})
        version = await self.assets.active_version(runtime)
        if version is None:
            raise GradeRuntimeUnavailableError(params={"runtime": runtime})
        async with self.load_lock:
            cached = self.modules.get(runtime)
            if cached is not None and cached[0] == version:
                return cached[1], version
            target = (
                _ensure_dir(self.cache_dir / runtime / _safe_segment(version))
                / f"{_safe_segment(entry)}.{self.engine_tag}.cwasm"
            )
            if not target.exists():
                data = await self.assets.read_active(runtime, entry)
                if data is None:
                    raise GradeRuntimeUnavailableError(params={"runtime": runtime})
                reason = await self._compile(
                    data, target, learner=False, seconds=RUNTIME_COMPILE_SECONDS
                )
                if reason is not None:
                    raise GradeRuntimeUnavailableError(params={"runtime": runtime})
            self.modules[runtime] = (version, target)
        return target, version

    async def _python_stdlib(self, version: str) -> Path:
        """Copy the active CPython standard library to a local read-only cache."""
        async with self.load_lock:
            ready = self.stdlib_dirs.get(version)
            if ready is not None:
                return ready
            target = self.cache_dir / PYTHON_RUNTIME / _safe_segment(version) / "lib"
            if not (target.parent / ".complete").exists():
                await self._materialize_stdlib(target)
            self.stdlib_dirs[version] = target
            return target

    async def _materialize_stdlib(self, target: Path) -> None:
        """Write ``lib/...`` of the active version under ``target`` atomically."""
        lister = self.assets
        list_active = getattr(lister, "list_active", None)
        if lister is None or list_active is None:
            raise GradeRuntimeUnavailableError(params={"runtime": PYTHON_RUNTIME})
        paths: list[str] = await list_active(PYTHON_RUNTIME)
        staging = Path(tempfile.mkdtemp(dir=_ensure_dir(target.parent.parent)))
        try:
            for raw in paths:
                parts = PurePosixPath(raw).parts
                if not parts or parts[0] != "lib" or ".." in parts:
                    continue
                data = await lister.read_active(PYTHON_RUNTIME, raw)
                if data is None:
                    continue
                dest = staging.joinpath(*parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
            (staging / "lib").mkdir(exist_ok=True)
            # CPython looks for lib-dynload (exec_prefix); the WASI build has none.
            for stdlib in (staging / "lib").glob("python3*"):
                (stdlib / "lib-dynload").mkdir(exist_ok=True)
            (staging / ".complete").touch()
            _replace_keeping_modules(staging, target.parent)
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)


def _replace_keeping_modules(staging: Path, dest: Path) -> None:
    """Move ``staging`` to ``dest``, keeping compiled runtime modules of ``dest``."""
    if dest.exists():
        for item in dest.glob("*.cwasm"):
            os.replace(item, staging / item.name)
        shutil.rmtree(dest)
    os.replace(staging, dest)


def _safe_segment(value: str) -> str:
    """Return a path segment safe for the local cache."""
    return "".join(c if c.isalnum() or c in "._+-" else "_" for c in value) or "v"


def _ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path
