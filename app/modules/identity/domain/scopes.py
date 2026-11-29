"""MCP servers, scopes and task presets (spec MCP-8)."""

from dataclasses import dataclass
from typing import Literal

from app.shared.actor import Role
from app.shared.contracts.auth import (
    AUDIENCE_MCP_ADMISSION,
    AUDIENCE_MCP_APP,
    AUDIENCE_MCP_LIBRARIAN,
    AUDIENCE_MCP_LIBRARY,
)
from app.shared.lms_scopes import (
    COURSES_DELETE,
    COURSES_READ,
    COURSES_WRITE,
    LEGACY_ALIASES,
    MODULES_WRITE,
)
from app.shared.mcp_scopes import (
    ADMISSION_APPLICANT_ROLES,
    ADMISSION_ROLES,
    APP_SOURCES,
    LIBRARIAN_ROLES,
    LIBRARY_ROLES,
    SCOPE_CATALOG,
    ScopeInfo,
    scopes_for_roles,
)

__all__ = ["SCOPE_CATALOG", "ScopeInfo", "scopes_for_roles"]

Server = Literal[
    "student", "lms", "admin", "teacher", "app", "admission", "library", "librarian"
]
SERVERS: tuple[Server, ...] = (
    "student",
    "lms",
    "admin",
    "teacher",
    "app",
    "admission",
    "library",
    "librarian",
)

# Roles that may connect to a server. For "lms" the real check (edit permission
# on some course) happens at call time (MCP-5).
ALLOWED_SERVER_ROLES: dict[str, frozenset[Role]] = {
    "student": frozenset({Role.STUDENT}),
    "lms": frozenset(
        {Role.TEACHER, Role.STUDENT, Role.LMS_ADMIN, Role.LMS_CREATOR, Role.ADMIN}
    ),
    "admin": frozenset({Role.ADMIN}),
    # Teacher tools only for teachers: an administrator reads through "admin".
    "teacher": frozenset({Role.TEACHER}),
    # Applicants (students) and admission staff; each scope narrows it further.
    "admission": ADMISSION_ROLES,
    # Every signed-in person reads; librarians and administrators manage.
    "library": LIBRARY_ROLES,
    "librarian": LIBRARIAN_ROLES,
}
# "app" serves the tools of its sources: any of their roles may connect.
ALLOWED_SERVER_ROLES["app"] = frozenset().union(
    *(ALLOWED_SERVER_ROLES[source] for source in APP_SOURCES)
)

AUDIENCE_BY_SERVER: dict[str, str] = {
    "student": "mcp-student",
    "lms": "mcp-lms",
    "admin": "mcp-admin",
    "teacher": "mcp-teacher",
    "app": AUDIENCE_MCP_APP,
    "admission": AUDIENCE_MCP_ADMISSION,
    "library": AUDIENCE_MCP_LIBRARY,
    "librarian": AUDIENCE_MCP_LIBRARIAN,
}


@dataclass(frozen=True, slots=True)
class Preset:
    """A named set of scopes for a typical task."""

    key: str
    scopes: tuple[str, ...]


PRESETS: dict[str, tuple[Preset, ...]] = {
    "student": (
        Preset("study-planner", ("schedule:read", "homework:read", "materials:read")),
        Preset("grades", ("marks:read", "attendance:read")),
        Preset(
            "revision",
            ("materials:read", "files:read", "flashcards:read", "flashcards:write"),
        ),
    ),
    "lms": (
        Preset("course-reviewer", (COURSES_READ,)),
        Preset("module-editor", (COURSES_READ, MODULES_WRITE)),
        Preset("course-author", (COURSES_READ, COURSES_WRITE, MODULES_WRITE)),
        Preset(
            "course-manager",
            (COURSES_READ, COURSES_WRITE, COURSES_DELETE, MODULES_WRITE),
        ),
    ),
    "admin": (
        Preset("attendance-analyst", ("attendance:read", "groups:read")),
        Preset("timetable-viewer", ("timetable:read", "groups:read")),
    ),
    "teacher": (
        Preset("daily-planner", ("schedule:read", "groups:read", "journal:read")),
        Preset("gradebook", ("journal:read", "marks:read", "marks:write")),
        Preset(
            "classroom-assistant",
            ("schedule:read", "homework:write", "materials:generate"),
        ),
        Preset("lesson-planner", ("lesson-plans:write", "materials:generate")),
    ),
    # Applicant scopes only: staff scopes are never in a preset.
    "admission": (
        Preset(
            "read",
            tuple(
                info.scope
                for info in SCOPE_CATALOG["admission"]
                if not info.write and info.roles & ADMISSION_APPLICANT_ROLES
            ),
        ),
        Preset(
            "full",
            tuple(
                info.scope
                for info in SCOPE_CATALOG["admission"]
                if info.roles & ADMISSION_APPLICANT_ROLES
            ),
        ),
    ),
    "library": (
        Preset("reader", tuple(info.scope for info in SCOPE_CATALOG["library"])),
    ),
    "librarian": (
        Preset(
            "read",
            tuple(info.scope for info in SCOPE_CATALOG["librarian"] if not info.write),
        ),
        Preset("full", tuple(info.scope for info in SCOPE_CATALOG["librarian"])),
    ),
}
# The presets of "app" are those of its sources, their scopes namespaced.
PRESETS["app"] = tuple(
    Preset(
        f"{source}-{preset.key}",
        tuple(f"{source}:{scope}" for scope in preset.scopes),
    )
    for source in APP_SOURCES
    for preset in PRESETS[source]
)


def scope_names(server: str) -> frozenset[str]:
    """All scopes of a server (the LMS also accepts its pre-split names)."""
    names = frozenset(info.scope for info in SCOPE_CATALOG.get(server, ()))
    if server == "lms":
        return names | frozenset(LEGACY_ALIASES)
    if server == "app":
        return names | frozenset(f"lms:{alias}" for alias in LEGACY_ALIASES)
    return names


def source_of_scope(scope: str) -> str | None:
    """The source server of a namespaced app scope (`teacher:marks:write`)."""
    source, _, rest = scope.partition(":")
    return source if rest and source in APP_SOURCES else None


def app_scopes_for_roles(
    scopes: frozenset[str], roles: frozenset[Role] | set[Role]
) -> frozenset[str]:
    """The namespaced app scopes whose source server one of the roles may use.

    A student gets the LMS source read-only: its write scopes are never offered.
    A scope with its own role list (admission staff or applicant) needs one of them.
    """
    student_only = Role.STUDENT in roles and not set(roles) & (
        ALLOWED_SERVER_ROLES["lms"] - {Role.STUDENT}
    )
    lms_writes = {f"lms:{info.scope}" for info in SCOPE_CATALOG["lms"] if info.write}
    held = scopes_for_roles("app", roles)
    return frozenset(
        scope
        for scope in scopes
        if (source := source_of_scope(scope)) is not None
        and role_may_use_server(roles, source)
        and not (student_only and scope in lms_writes)
        and (scope in held or not scope.startswith("admission:"))
    )


def role_may_use_server(roles: frozenset[Role] | set[Role], server: str) -> bool:
    """True when one of the roles may connect to the server."""
    allowed = ALLOWED_SERVER_ROLES.get(server, frozenset())
    return bool(allowed & set(roles))


def server_from_audience(value: str) -> Server | None:
    """Map an audience name (`mcp-student`) to an MCP server (or None)."""
    for server in SERVERS:
        if value.strip() == AUDIENCE_BY_SERVER[server]:
            return server
    return None


def server_from_resource(value: str, mcp_base: str) -> Server | None:
    """Map an RFC 8707 resource to a server: only this deployment's exact URL."""
    cleaned = value.strip().rstrip("/")
    for server in SERVERS:
        if cleaned == f"{mcp_base.rstrip('/')}/{server}":
            return server
    return None
