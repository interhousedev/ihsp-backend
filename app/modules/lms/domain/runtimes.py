"""Runtime profiles of the code block: what runs the learner's code, and its limits.

The browser loads a runtime on demand from ``/v1/lms/runtimes/<asset_key>/...``
(the files live in our object storage, so the frame stays same-origin). Isolated
grading runs the hidden tests on the server and exists only for the runtimes
marked ``isolated``; the others are graded in the browser.
"""

from dataclasses import dataclass
from types import MappingProxyType
from typing import Final, Literal, get_args

from app.shared.contracts.lms_blocks import CodeRuntime

RuntimeId = CodeRuntime
LoaderKind = Literal[
    "worker", "sqljs", "pyodide", "clang", "webr", "xeus", "preview", "validator"
]
RUNTIME_IDS: Final[tuple[str, ...]] = get_args(CodeRuntime)


@dataclass(frozen=True, slots=True)
class RuntimeProfile:
    """One runtime: labels, how the browser loads it and its limits.

    ``asset_key`` names the runtime files the admin downloads to object storage
    (``None``: nothing to download, the browser has it). ``isolated`` means the
    server can grade it with private tests.
    """

    id: str
    labels: MappingProxyType[str, str]
    loader: LoaderKind
    asset_key: str | None
    isolated: bool
    pilot: bool = False
    default_time_limit_ms: int = 5_000
    max_time_limit_ms: int = 30_000
    default_memory_mb: int = 256
    max_memory_mb: int = 512


def _labels(en: str, ru: str, uz: str) -> MappingProxyType[str, str]:
    """Return read-only labels by language."""
    return MappingProxyType({"en": en, "ru": ru, "uz": uz})


_PROFILES: Final[tuple[RuntimeProfile, ...]] = (
    RuntimeProfile(
        "javascript",
        _labels("JavaScript", "JavaScript", "JavaScript"),
        "worker",
        None,
        isolated=True,
    ),
    RuntimeProfile("sql", _labels("SQL", "SQL", "SQL"), "sqljs", "sqljs", True),
    RuntimeProfile(
        "python",
        _labels("Python", "Python", "Python"),
        "pyodide",
        "pyodide",
        isolated=True,
    ),
    RuntimeProfile(
        "c",
        _labels("C", "C", "C"),
        "clang",
        "clang",
        isolated=True,
        pilot=True,
        default_time_limit_ms=10_000,
        max_time_limit_ms=60_000,
    ),
    RuntimeProfile(
        "cpp",
        _labels("C++", "C++", "C++"),
        "clang",
        "clang",
        isolated=True,
        pilot=True,
        default_time_limit_ms=10_000,
        max_time_limit_ms=60_000,
    ),
    RuntimeProfile(
        "r",
        _labels("R", "R", "R"),
        "webr",
        "webr",
        isolated=False,
        default_time_limit_ms=15_000,
        max_time_limit_ms=60_000,
        default_memory_mb=512,
        max_memory_mb=1024,
    ),
    RuntimeProfile(
        "haskell",
        _labels("Haskell", "Haskell", "Haskell"),
        "xeus",
        "xeus-haskell",
        isolated=False,
        pilot=True,
        default_time_limit_ms=15_000,
        max_time_limit_ms=60_000,
        default_memory_mb=512,
        max_memory_mb=1024,
    ),
    RuntimeProfile(
        "web",
        _labels(
            "Web preview (HTML, CSS, JS)",
            "Веб-превью (HTML, CSS, JS)",
            "Veb koʻrinish (HTML, CSS, JS)",
        ),
        "preview",
        None,
        isolated=False,
    ),
    RuntimeProfile(
        "validate",
        _labels(
            "Validate (YAML, JSON, TOML, INI)",
            "Проверка (YAML, JSON, TOML, INI)",
            "Tekshiruv (YAML, JSON, TOML, INI)",
        ),
        "validator",
        None,
        isolated=False,
        default_time_limit_ms=2_000,
        max_time_limit_ms=10_000,
        default_memory_mb=64,
        max_memory_mb=128,
    ),
)

RUNTIMES: Final[MappingProxyType[str, RuntimeProfile]] = MappingProxyType(
    {profile.id: profile for profile in _PROFILES}
)
"""Every runtime profile by id, in the order the editor lists them."""

ISOLATED_RUNTIMES: Final[frozenset[str]] = frozenset(
    profile.id for profile in _PROFILES if profile.isolated
)

MIN_TIME_LIMIT_MS: Final = 1000
MAX_TIME_LIMIT_MS: Final = max(p.max_time_limit_ms for p in _PROFILES)
MIN_MEMORY_MB: Final = 16
MAX_MEMORY_MB: Final = max(p.max_memory_mb for p in _PROFILES)


def runtime(runtime_id: str) -> RuntimeProfile:
    """Return the profile of a runtime.

    Raises:
        KeyError: No such runtime.
    """
    return RUNTIMES[runtime_id]


def check_limits(runtime_id: str, time_limit_ms: int, memory_mb: int) -> None:
    """Refuse limits above the runtime's maximum.

    Raises:
        ValueError: A limit is above what the runtime allows.
    """
    profile = runtime(runtime_id)
    if time_limit_ms > profile.max_time_limit_ms:
        raise ValueError(
            f"{runtime_id} allows time_limit_ms up to {profile.max_time_limit_ms}"
        )
    if memory_mb > profile.max_memory_mb:
        raise ValueError(f"{runtime_id} allows memory_mb up to {profile.max_memory_mb}")
