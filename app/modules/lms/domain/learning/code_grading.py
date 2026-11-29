"""Isolated (server-side) grading of a code block: jobs, outcomes and rules.

The learner's program runs in a sandbox once per test: a WASI module under
wasmtime (C, C++, Python, JavaScript) or an in-memory SQLite database (SQL).
Each run is capped by the block's time and memory limits and an output cap;
it sees no environment, network or host files. A test passes when the run
ends without an error and its standard output equals the expected output after
trailing whitespace is removed from every line and trailing blank lines are
dropped. Hidden tests are graded on the server only: their result shows
whether they passed and an error category, never their input or output.
"""

import re
from dataclasses import dataclass
from typing import Final, Literal

from app.shared.base_error import BaseError, ConflictError, ValidationFailedError

MAX_WASM_BYTES: Final = 8 * 1024 * 1024
"""Largest learner-compiled WASI module accepted (decoded)."""
MAX_OUTPUT_BYTES: Final = 64 * 1024
"""Cap of the standard output (and of the standard error) of one run."""
MAX_DETAIL_CHARS: Final = 2_000
"""Cap of the error detail shown for a visible test."""
MAX_GRADE_SECONDS: Final = 90.0
"""Wall time budget of one grade request; tests past it fail as time_limit."""
WASI_MODULE: Final = "wasi_snapshot_preview1"
"""The only import module a learner-submitted module may use."""

WASM_RUNTIMES: Final[frozenset[str]] = frozenset({"c", "cpp"})
"""Runtimes graded from a learner-compiled WASI module."""
SOURCE_RUNTIMES: Final[frozenset[str]] = frozenset({"python", "javascript", "sql"})
"""Runtimes graded from source code."""

RunError = Literal[
    "time_limit",
    "memory_limit",
    "output_limit",
    "runtime_error",
    "invalid_program",
]


@dataclass(frozen=True, slots=True)
class SandboxJob:
    """One run of the learner's program for one test.

    ``source`` is the program (Python, JavaScript or SQL) and ``check`` the
    test's own code: appended to the program for Python and JavaScript, run
    after it as the query whose output counts for SQL. ``setup`` is SQL run
    before the program (the test's standard input). ``wasm`` is the learner's
    compiled module for C and C++.
    """

    runtime: str
    source: str
    wasm: bytes | None
    stdin: str
    check: str
    time_limit_ms: int
    memory_mb: int


@dataclass(frozen=True, slots=True)
class SandboxRun:
    """What one run produced: output, and an error category with its detail."""

    stdout: str
    error: RunError | None = None
    detail: str = ""


def normalize_output(text: str) -> str:
    """Drop trailing whitespace of every line and trailing blank lines."""
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


_SQL_SEPARATOR = re.compile(r"^-+(-\+-+)*\s*$")


def sql_rows(text: str) -> str:
    """The rows of an SQL result: no header and ``--+--`` line, cells " | "-joined.

    The browser prints a header table and the server prints ``a|b`` rows; both
    sides, and the teacher's expected output, compare in this one form. NULL is
    an empty cell, as the server prints it (the browser shows ``NULL``).
    """
    lines = text.replace("\r\n", "\n").split("\n")

    def separator(index: int) -> bool:
        return index < len(lines) and bool(_SQL_SEPARATOR.match(lines[index]))

    def cell(value: str) -> str:
        value = value.strip()
        return "" if value == "NULL" else value

    rows = [
        " | ".join(cell(value) for value in line.split("|"))
        for index, line in enumerate(lines)
        if not separator(index) and not separator(index + 1)
    ]
    return "\n".join(rows)


def output_matches(run: SandboxRun, expected_stdout: str, runtime: str = "") -> bool:
    """A test passes when the run ended cleanly and printed the expected output.

    SQL compares result rows only (see ``sql_rows``), as the browser grader does.
    """
    if run.error is not None:
        return False
    actual, expected = run.stdout, expected_stdout
    if runtime == "sql":
        actual, expected = sql_rows(actual), sql_rows(expected)
    return normalize_output(actual) == normalize_output(expected)


def build_program(source: str, check: str) -> str:
    """Return the Python or JavaScript program of one test: source, then checks."""
    if not check.strip():
        return source
    return f"{source}\n\n{check}\n"


class GradeSubmissionTooLargeError(BaseError):
    """The submitted WASI module is larger than 8 MB."""

    code = "lms/grade-too-large"
    status = 413
    message_key = "lms-learn-grade-too-large"


class GradeSubmissionInvalidError(ValidationFailedError):
    """The submission does not fit the runtime (missing source, bad module)."""

    code = "lms/grade-invalid"
    message_key = "lms-learn-grade-invalid"


class GradeRuntimeUnavailableError(ConflictError):
    """The server runtime of this language is not installed by an administrator."""

    code = "lms/grade-runtime-unavailable"
    message_key = "lms-learn-grade-runtime-unavailable"


class GradeBusyError(BaseError):
    """Every grading slot stayed busy for the queue time; retry after a moment."""

    code = "lms/grade-busy"
    status = 503
    message_key = "lms-learn-grade-busy"


class GradeInProgressError(ConflictError):
    """A grade with the same Idempotency-Key is still running."""

    code = "lms/grade-in-progress"
    message_key = "lms-learn-grade-in-progress"
