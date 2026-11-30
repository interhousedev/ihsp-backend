"""Exam templates: the sandboxed renderer, the parameter schema and the service."""

import asyncio

from app.modules.lms.application.exam_templates import ExamTemplateService
from app.modules.lms.domain.exam_default_templates import builtin_template
from app.modules.lms.domain.exam_render import (
    MAX_OUTPUT_CHARS,
    ExamRenderError,
    compile_template,
    render_body,
)
from app.modules.lms.domain.exam_templates import (
    ExamParamsInvalidError,
    ExamTemplateInvalidError,
    check_block_params,
    parse_params_schema,
    resolve_params,
)
from app.modules.lms.domain.step_content import ExamBlock
from app.modules.lms.infrastructure.exam_template_store import MemoryExamTemplateStore

import pytest

LABEL = {"en": "Desmos", "ru": "Desmos", "uz": "Desmos"}
SCHEMA = [
    {"name": "show_desmos", "type": "bool", "default": True, "label": LABEL},
    {
        "name": "accent",
        "type": "enum",
        "default": "blue",
        "options": ["blue", "teal"],
        "label": LABEL,
    },
]


def _service() -> ExamTemplateService:
    return ExamTemplateService(
        MemoryExamTemplateStore(),
        lms_origin="http://lms.test",
        admin_origin="http://admin.test",
    )


def test_autoescape() -> None:
    out = render_body(compile_template("{{ x }}"), {"x": "<script>1</script>"})
    assert "<script>" not in out and "&lt;script&gt;" in out


def test_sandbox_blocks_dunder() -> None:
    template = compile_template("{{ x.__class__.__mro__ }}")
    with pytest.raises(ExamRenderError):
        render_body(template, {"x": "a"})


def test_strict_undefined() -> None:
    with pytest.raises(ExamRenderError):
        render_body(compile_template("{{ missing }}"), {})


def test_output_cap() -> None:
    template = compile_template("{% for i in range(n) %}xxxxxxxxxx{% endfor %}")
    with pytest.raises(ExamRenderError):
        render_body(template, {"n": MAX_OUTPUT_CHARS // 10 + 10})


def test_syntax_error_has_line() -> None:
    with pytest.raises(ExamTemplateInvalidError) as info:
        compile_template("ok\n{% if %}")
    assert info.value.params.get("line") == 2


def test_include_rejected() -> None:
    with pytest.raises(ExamTemplateInvalidError):
        compile_template("{% include 'x' %}")


def test_params_schema_and_values() -> None:
    schema = parse_params_schema(SCHEMA)
    assert resolve_params(schema, {}) == {"show_desmos": True, "accent": "blue"}
    assert resolve_params(schema, {"accent": "pink"})["accent"] == "blue"
    with pytest.raises(ExamParamsInvalidError):
        check_block_params(schema, {"unknown": True})
    with pytest.raises(ExamParamsInvalidError):
        check_block_params(schema, {"accent": "pink"})


def test_params_schema_rejects_bad_names() -> None:
    bad = [{"name": "Bad-Name", "type": "bool", "default": True, "label": LABEL}]
    with pytest.raises(ExamTemplateInvalidError):
        parse_params_schema(bad)


def test_exam_block_template_params_default() -> None:
    assert ExamBlock(kind="sat").template_params == {}
    block = ExamBlock(kind="sat", template_params={"show_desmos": True})
    assert block.template_params["show_desmos"] is True


def test_builtin_preview_has_no_answers() -> None:
    template = builtin_template("sat", "desktop")
    assert template is not None
    frame = _service().preview(
        "sat",
        "desktop",
        template.source,
        [p.model_dump(mode="json") for p in template.params_schema],
        {"show_desmos": True},
        lang="uz",
    )
    assert "data-answer" in frame.html
    assert "correct" not in frame.html.lower()
    assert frame.frames == ["https://www.desmos.com"]


def test_check_blocks_unknown_param() -> None:
    service = _service()
    block = ExamBlock(kind="sat", template_params={"nope": True})
    with pytest.raises(ExamParamsInvalidError):
        asyncio.run(service.check_blocks([block]))
    ok = ExamBlock(kind="sat", template_params={"show_desmos": False})
    asyncio.run(service.check_blocks([ok]))
