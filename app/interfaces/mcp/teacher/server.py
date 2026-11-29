"""The Teachers MCP server: the teacher's own lessons, groups and controls."""

from app.interfaces.mcp import list_notifications, upload_file
from app.interfaces.mcp.catalog import CatalogMcp
from app.interfaces.mcp.deps import McpDeps
from app.interfaces.mcp.factory import finish_catalog, make_toolkit
from app.interfaces.mcp.teacher import ai_tools
from app.interfaces.mcp.teacher.tools import (
    assessments_read,
    assessments_write,
    course_certificates,
    groups,
    homework,
    homework_review,
    journal,
    marks_read,
    marks_write,
    question_bank,
    schedule,
    workoffs,
)
from app.shared.brand import current_brand

from mcp.server.fastmcp import FastMCP

TOOL_MODULES = (
    schedule,
    groups,
    journal,
    homework,
    homework_review,
    marks_read,
    marks_write,
    assessments_read,
    assessments_write,
    workoffs,
    question_bank,
    course_certificates,
    upload_file,
    list_notifications,
)


def build_teacher_server(deps: McpDeps) -> FastMCP:
    """Create the Teachers server with all its tools registered."""
    kit = make_toolkit(
        deps,
        "teacher",
        title=f"{current_brand().name} Teachers",
        instructions_key="mcp-instructions-teacher",
        cls=CatalogMcp,
    )
    for module in TOOL_MODULES:
        module.register(kit)
    ai_tools.register(kit)
    finish_catalog(kit, "teacher", ["find_feature", "get_today", "get_timetable"])
    return kit.mcp
