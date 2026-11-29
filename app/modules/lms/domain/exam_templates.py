"""Exam templates: one Jinja page per exam kind and device, with typed parameters.

An administrator uploads the template of a kind (``sat``, ``ap``, ``custom``) for
one device (``desktop`` or ``mobile``) together with the schema of its parameters
(like the certificate parameters: ``show_desmos`` and the like). An exam block
keeps its own parameter values (``ExamBlock.template_params``); missing values
take the schema defaults.
"""

import math
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Literal, get_args
from uuid import UUID

from app.shared.base_error import NotFoundError, ValidationFailedError

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

ExamTemplateKind = Literal["sat", "ap", "custom"]
ExamDevice = Literal["desktop", "mobile"]
ParamType = Literal["bool", "string", "number", "enum"]
ParamValue = bool | str | float

EXAM_TEMPLATE_KINDS: Final = frozenset(get_args(ExamTemplateKind))
EXAM_DEVICES: Final = frozenset(get_args(ExamDevice))
MAX_SOURCE_BYTES: Final = 200_000
MAX_PARAMS: Final = 32
MAX_STRING_PARAM: Final = 2000
MAX_ENUM_OPTIONS: Final = 32
PARAM_NAME: Final = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


class ExamTemplateNotFoundError(NotFoundError):
    """No stored template of this kind and device (and no built-in one)."""

    code = "lms/exam-template-not-found"
    message_key = "lms-exam-template-not-found"


class ExamTemplateInvalidError(ValidationFailedError):
    """The template source or its parameter schema is not acceptable.

    ``params``: ``reason`` (``syntax``, ``too-large``, ``params``, ``kind``,
    ``device``) and, for a syntax error, ``line`` and ``detail``.
    """

    code = "lms/exam-template-invalid"
    message_key = "lms-exam-template-invalid"


class ExamParamsInvalidError(ValidationFailedError):
    """An exam block's parameter values do not match its template's schema."""

    code = "lms/exam-params-invalid"
    message_key = "lms-exam-params-invalid"


class ParamLabel(BaseModel):
    """The label of a parameter in the three interface languages."""

    model_config = ConfigDict(extra="forbid")

    en: str = Field(default="", max_length=120)
    ru: str = Field(default="", max_length=120)
    uz: str = Field(default="", max_length=120)


class TemplateParam(BaseModel):
    """One parameter a template reads as ``params.<name>``."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=PARAM_NAME.pattern)
    type: ParamType
    default: ParamValue | None = None
    options: list[str] | None = Field(default=None, max_length=MAX_ENUM_OPTIONS)
    label: ParamLabel = Field(default_factory=ParamLabel)

    @model_validator(mode="after")
    def _consistent(self) -> "TemplateParam":
        """Enums list distinct options; the default has the parameter's type."""
        if self.type == "enum":
            options = self.options or []
            if not options or len(set(options)) != len(options):
                raise ValueError("an enum needs distinct options")
            if any(not item or len(item) > 64 for item in options):
                raise ValueError("enum options are 1 to 64 characters")
        elif self.options is not None:
            raise ValueError("only an enum has options")
        self.default = (
            _fallback(self) if self.default is None else coerce(self, self.default)
        )
        return self


def _fallback(param: TemplateParam) -> ParamValue:
    """Return the value of a parameter whose schema gives no default."""
    if param.type == "bool":
        return False
    if param.type == "number":
        return 0.0
    if param.type == "enum":
        return (param.options or [""])[0]
    return ""


def _coerce_number(param: TemplateParam, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{param.name}: expected a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{param.name}: expected a finite number")
    return number


def coerce(param: TemplateParam, value: object) -> ParamValue:
    """Return ``value`` as the parameter's type.

    Raises:
        ValueError: The value does not fit the parameter.
    """
    if param.type == "bool":
        if isinstance(value, bool):
            return value
        raise ValueError(f"{param.name}: expected true or false")
    if param.type == "number":
        return _coerce_number(param, value)
    if not isinstance(value, str):
        raise ValueError(f"{param.name}: expected text")
    if param.type == "enum" and value not in (param.options or []):
        raise ValueError(f"{param.name}: not one of the options")
    if len(value) > MAX_STRING_PARAM:
        raise ValueError(f"{param.name}: text is too long")
    return value


def parse_params_schema(raw: object) -> list[TemplateParam]:
    """Return the validated parameter schema of a template.

    Raises:
        ExamTemplateInvalidError: Not a list of at most 32 well-formed parameters
            with distinct names.
    """
    if not isinstance(raw, list) or len(raw) > MAX_PARAMS:
        raise ExamTemplateInvalidError(
            params={"reason": "params", "max": MAX_PARAMS},
            support_details="params_schema must be a list of at most 32 items",
        )
    try:
        params = [TemplateParam.model_validate(item) for item in raw]
    except ValidationError as exc:
        raise ExamTemplateInvalidError(
            params={"reason": "params"}, support_details=str(exc)[:500]
        ) from exc
    names = [param.name for param in params]
    if len(set(names)) != len(names):
        raise ExamTemplateInvalidError(
            params={"reason": "params"}, support_details="duplicate parameter names"
        )
    return params


def check_block_params(
    schema: list[TemplateParam], values: dict[str, ParamValue]
) -> dict[str, ParamValue]:
    """Return the block's values coerced to the schema (saving a block).

    Raises:
        ExamParamsInvalidError: An unknown name or a value of the wrong type.
    """
    by_name = {param.name: param for param in schema}
    checked: dict[str, ParamValue] = {}
    for name, value in values.items():
        param = by_name.get(name)
        if param is None:
            raise ExamParamsInvalidError(params={"name": name, "reason": "unknown"})
        try:
            checked[name] = coerce(param, value)
        except ValueError as exc:
            raise ExamParamsInvalidError(
                params={"name": name, "reason": "type"}, support_details=str(exc)
            ) from exc
    return checked


def resolve_params(
    schema: list[TemplateParam], values: dict[str, Any]
) -> dict[str, ParamValue]:
    """Return every parameter of the schema: the block's value or the default.

    Rendering never fails on parameters: a value saved before the schema
    changed and no longer fits is replaced by the default, unknown names drop.
    """
    resolved: dict[str, ParamValue] = {}
    for param in schema:
        default = param.default if param.default is not None else _fallback(param)
        if param.name in values:
            try:
                resolved[param.name] = coerce(param, values[param.name])
                continue
            except ValueError:
                pass
        resolved[param.name] = default
    return resolved


def check_kind(kind: str, device: str) -> tuple[ExamTemplateKind, ExamDevice]:
    """Return the kind and device of a request, or raise for unknown ones."""
    if kind not in EXAM_TEMPLATE_KINDS:
        raise ExamTemplateNotFoundError(params={"kind": kind})
    if device not in EXAM_DEVICES:
        raise ExamTemplateNotFoundError(params={"variant": device})
    return kind, device  # type: ignore[return-value]


@dataclass(frozen=True, slots=True)
class ExamTemplate:
    """A template of one exam kind and device (stored or built in)."""

    kind: ExamTemplateKind
    variant: ExamDevice
    source: str
    params_schema: list[TemplateParam]
    builtin: bool = False
    id: UUID | None = None
    updated_by: UUID | None = None
    updated_at: datetime | None = None
