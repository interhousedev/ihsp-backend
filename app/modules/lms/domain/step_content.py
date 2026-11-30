"""Step content: the JSON document of a course step (spec -> Course versioning)."""

import copy
import hashlib
import json
import math
import secrets
from collections.abc import Collection, Iterator
from typing import Annotated, Any, Literal
from uuid import UUID

from app.modules.lms.domain.embed_providers import (
    EmbedUrlError,
    normalize_embed,
    normalize_frame_origin,
    normalize_iframes,
)
from app.modules.lms.domain.exam_templates import (
    MAX_PARAMS,
    MAX_STRING_PARAM,
    PARAM_NAME,
)
from app.modules.lms.domain.runtimes import (
    MAX_MEMORY_MB,
    MAX_TIME_LIMIT_MS,
    MIN_MEMORY_MB,
    MIN_TIME_LIMIT_MS,
    check_limits,
    runtime,
)
from app.shared.contracts.lms_blocks import CodeGrading, CodeRuntime, ValidateFormat
from app.shared.rich_text import sanitize_html

from pydantic import BaseModel, Field, field_validator, model_validator

ShowAnswers = Literal["never", "after_submit", "after_pass", "after_last_attempt"]
QuestionType = Literal[
    "single",
    "multiple",
    "text",
    "number",
    "sorting",
    "matching",
    "table",
    "blanks",
    "random_number",
    "formula",
    "free",
    "code",
]
FormulaMode = Literal["symbolic", "numeric"]
VideoSource = Literal["link", "upload"]
CaptionLang = Literal["uz", "ru", "en"]
InteractionKind = Literal["question", "note", "link"]
MAX_TABLE_SIDE = 30
MAX_VARIABLES = 10


class Card(BaseModel):
    """A flash card of a flash card block."""

    id: str = ""
    front: str
    back: str


class Option(BaseModel):
    """An answer option of a single or multiple choice question."""

    id: str = ""
    text: str
    correct: bool = False
    pinned: bool = False


class AnswerConfig(BaseModel):
    """Accepted answers of a text or number question."""

    accepted: list[str] | None = None
    regex: str | None = None
    case_sensitive: bool = False
    value: float | None = None
    tolerance: float = 0.0


class Pair(BaseModel):
    """A left item and its right match of a matching question."""

    id: str = ""
    left: str
    right: str


class TableSpec(BaseModel):
    """A grid of a table question: the cells to mark are ``correct[row][column]``."""

    rows: list[str] = Field(default_factory=list, max_length=MAX_TABLE_SIDE)
    columns: list[str] = Field(default_factory=list, max_length=MAX_TABLE_SIDE)
    correct: list[list[bool]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _shape(self) -> "TableSpec":
        """``correct`` must have one row per row title and one cell per column."""
        if len(self.correct) != len(self.rows) or any(
            len(line) != len(self.columns) for line in self.correct
        ):
            raise ValueError("table.correct must match rows x columns")
        return self


class Blank(BaseModel):
    """One blank of a fill-in-the-blanks question.

    Marked ``{{n}}`` (1-based) in the prompt.
    """

    id: str = ""
    accepted: list[str] = Field(default_factory=list, max_length=50)
    regex: str | None = Field(default=None, max_length=200)
    case_sensitive: bool = False


class Variable(BaseModel):
    """A random variable of a generated numeric question."""

    name: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,15}$")
    min: float
    max: float
    integer: bool = True

    @model_validator(mode="after")
    def _range(self) -> "Variable":
        """The range must not be empty."""
        if self.min > self.max:
            raise ValueError("variable min must not exceed max")
        return self


class RandomSpec(BaseModel):
    """Variables and the formula of the answer; each attempt draws its own values."""

    variables: list[Variable] = Field(default_factory=list, max_length=MAX_VARIABLES)
    formula: str = Field(default="", max_length=500)
    tolerance: float = Field(default=0.01, ge=0)

    @model_validator(mode="after")
    def _unique(self) -> "RandomSpec":
        """Variable names are unique."""
        names = [variable.name for variable in self.variables]
        if len(set(names)) != len(names):
            raise ValueError("duplicate variable name")
        return self


class FormulaSpec(BaseModel):
    """The expected expression of a math formula question."""

    expression: str = Field(default="", max_length=500)
    variables: list[str] = Field(
        default_factory=lambda: ["x"], max_length=MAX_VARIABLES
    )
    mode: FormulaMode = "symbolic"
    tolerance: float = Field(default=1e-6, ge=0)


class CodeSpec(BaseModel):
    """A code question: no execution.

    The output is compared, or the answer is graded by hand.
    """

    language: str = Field(default="python", max_length=32)
    starter: str = Field(default="", max_length=10_000)
    expected_outputs: list[str] = Field(default_factory=list, max_length=20)


class Question(BaseModel):
    """A test question."""

    id: str = ""
    type: QuestionType
    prompt: str
    points: float = 1.0
    explanation: str | None = None
    options: list[Option] | None = None
    answer: AnswerConfig | None = None
    pairs: list[Pair] | None = Field(default=None, max_length=50)
    table: TableSpec | None = None
    blanks: list[Blank] | None = Field(default=None, max_length=50)
    random: RandomSpec | None = None
    formula: FormulaSpec | None = None
    code: CodeSpec | None = None
    # An exam question's reading passage: sanitized HTML shown in its own pane.
    passage: str = Field(default="", max_length=50_000)

    @field_validator("passage")
    @classmethod
    def _sanitize_passage(cls, value: str) -> str:
        return sanitize_html(value) if value.strip() else ""


class TestConfig(BaseModel):
    """Test settings (LMS-16)."""

    __test__ = False  # not a pytest class, despite the name

    max_attempts: int | None = None
    passing_score_pct: float = 60.0
    shuffle_questions: bool = False
    shuffle_options: bool = False
    pool_size: int | None = None
    time_limit_sec: int | None = None
    cooldown_sec: int | None = None
    show_answers: ShowAnswers = "after_submit"


class TextBlock(BaseModel):
    """A rich text block: HTML, sanitized on validation (``rich_text``)."""

    id: str = ""
    type: Literal["text"] = "text"
    html: str = ""

    @field_validator("html")
    @classmethod
    def _sanitize(cls, value: str) -> str:
        return normalize_iframes(sanitize_html(value))


class TestBlock(BaseModel):
    """A test block with its settings and questions."""

    __test__ = False  # not a pytest class, despite the name

    id: str = ""
    type: Literal["test"] = "test"
    config: TestConfig = Field(default_factory=TestConfig)
    questions: list[Question] = Field(default_factory=list)


class CaptionTrack(BaseModel):
    """A WebVTT caption track of a video (WCAG 1.2.2), one per language."""

    lang: CaptionLang
    label: str = Field(min_length=1, max_length=60)
    file_id: str
    default: bool = False

    @model_validator(mode="after")
    def _valid_file(self) -> "CaptionTrack":
        """The track is an uploaded `lms_captions` file."""
        try:
            UUID(self.file_id)
        except ValueError as exc:
            raise ValueError("a caption track needs a valid file_id") from exc
        return self


class VideoBlock(BaseModel):
    """A video: a link (YouTube, Vimeo, direct file) or an uploaded file.

    ``captions`` are uploaded WebVTT tracks: a native video plays them as
    ``<track>``s, over a YouTube/Vimeo embed the page draws them as an overlay.
    """

    id: str = ""
    type: Literal["video"] = "video"
    source: VideoSource = "link"
    url: str = Field(default="", max_length=2000)
    file_id: str | None = None
    caption: str = Field(default="", max_length=500)
    captions: list[CaptionTrack] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def _captions_are_consistent(self) -> "VideoBlock":
        """One track per language and at most one default track."""
        langs = [track.lang for track in self.captions]
        if len(set(langs)) != len(langs):
            raise ValueError("a video has at most one caption track per language")
        if sum(track.default for track in self.captions) > 1:
            raise ValueError("a video has at most one default caption track")
        return self

    @model_validator(mode="after")
    def _source_matches_fields(self) -> "VideoBlock":
        """An upload needs a file ID (and has no link); a link has no file."""
        if self.source == "upload":
            try:
                UUID(self.file_id or "")
            except ValueError as exc:
                raise ValueError("an uploaded video needs a valid file_id") from exc
            self.url = ""
        else:
            self.file_id = None
        return self


class FlashcardsBlock(BaseModel):
    """A block of flash cards studied with spaced repetition."""

    id: str = ""
    type: Literal["flashcards"] = "flashcards"
    cards: list[Card] = Field(default_factory=list)


class H5PBlock(BaseModel):
    """An uploaded H5P package, played in the browser with h5p-standalone."""

    id: str = ""
    type: Literal["h5p"] = "h5p"
    package_id: str = Field(default="", max_length=36)
    title: str = Field(default="", max_length=500)
    main_library: str = Field(default="", max_length=200)
    passing_score_pct: float = Field(default=0.0, ge=0, le=100)

    @model_validator(mode="after")
    def _package_id(self) -> "H5PBlock":
        """An empty package id is a block that has no package yet."""
        if self.package_id:
            try:
                UUID(self.package_id)
            except ValueError as exc:
                raise ValueError("h5p package_id must be a UUID") from exc
        return self


class InteractionOption(Option):
    """An answer option of an interactive video question, with its own feedback."""

    feedback: str = Field(default="", max_length=1000)


class Interaction(BaseModel):
    """A pause of an interactive video: a question, a note or a link.

    ``required`` questions count toward completing the block; ``pause`` stops the
    video at ``at_sec`` (otherwise the checkpoint shows while it keeps playing).
    """

    id: str = ""
    at_sec: float = Field(ge=0, le=24 * 3600)
    kind: InteractionKind = "question"
    text: str = Field(default="", max_length=2000)
    options: list[InteractionOption] = Field(default_factory=list, max_length=10)
    multiple: bool = False
    url: str = Field(default="", max_length=2000)
    points: float = Field(default=1.0, ge=0, le=100)
    required: bool = True
    pause: bool = True
    feedback_correct: str = Field(default="", max_length=1000)
    feedback_incorrect: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def _kind_fields(self) -> "Interaction":
        """Only questions keep options, feedback and ``required``.

        A link URL must be http(s) when set.
        """
        if self.url and not self.url.startswith(("https://", "http://")):
            raise ValueError("an interactive video link needs an http(s) URL")
        if self.kind != "question":
            self.options = []
            self.required = False
            self.feedback_correct = ""
            self.feedback_incorrect = ""
        return self


def _check_uuid(value: str | None, message: str) -> None:
    """Raise ``ValueError(message)`` unless the value is a UUID."""
    try:
        UUID(value or "")
    except ValueError as exc:
        raise ValueError(message) from exc


class VideoCaption(BaseModel):
    """A WebVTT caption track of an interactive video: an upload or an https URL."""

    lang: CaptionLang
    label: str = Field(min_length=1, max_length=60)
    file_id: str | None = None
    url: str = Field(default="", max_length=2000)
    default: bool = False

    @model_validator(mode="after")
    def _one_source(self) -> "VideoCaption":
        """Exactly one of an uploaded `lms_captions` file and an https URL."""
        if self.file_id:
            _check_uuid(self.file_id, "a caption track needs a valid file_id")
            self.url = ""
        elif not self.url.startswith("https://"):
            raise ValueError("a caption track needs a file_id or an https url")
        else:
            self.file_id = None
        return self


class VideoTranscript(BaseModel):
    """A transcript of an interactive video in one language: text or a file."""

    lang: CaptionLang
    text: str = Field(default="", max_length=100_000)
    file_id: str | None = None

    @model_validator(mode="after")
    def _one_source(self) -> "VideoTranscript":
        """Exactly one of the text and an uploaded file."""
        if self.file_id:
            _check_uuid(self.file_id, "a transcript needs a valid file_id")
            self.text = ""
        elif not self.text.strip():
            raise ValueError("a transcript needs text or a file_id")
        else:
            self.file_id = None
        return self


class InteractiveVideoBlock(BaseModel):
    """A video that pauses at timestamps for questions, notes and links."""

    id: str = ""
    type: Literal["interactive_video"] = "interactive_video"
    source: VideoSource = "link"
    url: str = Field(default="", max_length=2000)
    file_id: str | None = None
    caption: str = Field(default="", max_length=500)
    interactions: list[Interaction] = Field(default_factory=list, max_length=100)
    captions: list[VideoCaption] = Field(default_factory=list, max_length=3)
    transcripts: list[VideoTranscript] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def _source_and_order(self) -> "InteractiveVideoBlock":
        """Same source rules as a video; one caption and transcript per language.

        Interactions keep the author's order and their server-assigned ids; the
        player sorts them by ``at_sec``.
        """
        if self.source == "upload":
            _check_uuid(self.file_id, "an uploaded video needs a valid file_id")
            self.url = ""
        else:
            self.file_id = None
        for name, items in (
            ("caption", self.captions),
            ("transcript", self.transcripts),
        ):
            langs = [item.lang for item in items]
            if len(set(langs)) != len(langs):
                raise ValueError(f"a video has at most one {name} per language")
        if sum(track.default for track in self.captions) > 1:
            raise ValueError("a video has at most one default caption track")
        return self


def video_complete(block: InteractiveVideoBlock, answered: Collection[str]) -> bool:
    """Return True when every required question of the block has an answer.

    Answering is enough: a wrong answer still completes the checkpoint (the score
    shows correctness). Optional questions and notes never block completion.
    """
    return all(
        item.id in answered
        for item in block.interactions
        if item.kind == "question" and item.required
    )


ExamKind = Literal["sat", "ap", "custom"]
Calculator = Literal["none", "scientific", "graphing", "desmos"]
ExamResults = Literal["full", "score", "none"]
EXAM_QUESTION_TYPES = frozenset({"single", "multiple", "number", "text", "free"})


class ExamModule(BaseModel):
    """A timed module of an exam section (Bluebook: section 1, module 2)."""

    id: str = ""
    title: str = Field(default="", max_length=200)
    time_limit_sec: int = Field(default=1920, ge=60, le=14_400)
    questions: list[Question] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def _question_types(self) -> "ExamModule":
        """An exam asks only choice, number, text and free answer questions."""
        for question in self.questions:
            if question.type not in EXAM_QUESTION_TYPES:
                raise ValueError(f"exam question type not allowed: {question.type}")
        return self


class ExamSection(BaseModel):
    """A section of an exam: modules taken in order, optionally adaptive."""

    id: str = ""
    title: str = Field(default="", max_length=200)
    modules: list[ExamModule] = Field(default_factory=list, max_length=4)
    adaptive: bool = False


class ExamScaling(BaseModel):
    """The scaled score range of every section (SAT: 200 to 800)."""

    min_score: int = Field(default=200, ge=0, le=10_000)
    max_score: int = Field(default=800, ge=1, le=10_000)

    @model_validator(mode="after")
    def _range(self) -> "ExamScaling":
        """The maximum is above the minimum."""
        if self.max_score <= self.min_score:
            raise ValueError("max_score must be greater than min_score")
        return self


class ExamBlock(BaseModel):
    """A Bluebook-style digital test (SAT, AP or custom) with timed modules."""

    id: str = ""
    type: Literal["exam"] = "exam"
    title: str = Field(default="", max_length=200)
    kind: ExamKind = "custom"
    directions: str = Field(default="", max_length=5000)
    reference_sheet: str = Field(default="", max_length=20_000)
    calculator: Calculator = "none"
    sections: list[ExamSection] = Field(default_factory=list, max_length=6)
    scaling: ExamScaling | None = None
    # Values of the exam template's parameters (``show_desmos`` and the like);
    # checked against the template's schema when the step is saved.
    template_params: dict[str, bool | str | float] = Field(default_factory=dict)
    # Rules of the sitting (custom exams set them; SAT and AP keep the defaults).
    # ``break_sec``: an optional break offered between sections (0: none).
    break_sec: int = Field(default=0, ge=0, le=3600)
    # False: a question is locked once a later question of the module is answered.
    allow_back: bool = True
    shuffle_questions: bool = False
    shuffle_options: bool = False
    # full: scores and the review; score: scores only; none: neither.
    results: ExamResults = "full"
    max_attempts: int = Field(default=1, ge=1, le=10)

    @field_validator("template_params")
    @classmethod
    def _template_params(
        cls, value: dict[str, bool | str | float]
    ) -> dict[str, bool | str | float]:
        """At most 32 well-named values; texts up to 2000 characters."""
        if len(value) > MAX_PARAMS:
            raise ValueError(f"at most {MAX_PARAMS} template parameters")
        for name, item in value.items():
            if not PARAM_NAME.match(name):
                raise ValueError(f"bad template parameter name: {name}")
            if isinstance(item, str) and len(item) > MAX_STRING_PARAM:
                raise ValueError(f"template parameter {name} is too long")
            if isinstance(item, float) and not math.isfinite(item):
                raise ValueError(f"template parameter {name} is not finite")
        return value


class CodeTest(BaseModel):
    """A test of a code block.

    ``code`` is an assertion script (JavaScript, SQL, Python and the like);
    ``stdin`` and ``expected_stdout`` make an input/output test (C, C++ and any
    runtime with standard input). Hidden tests show only their name to students,
    and in isolated grading are not sent to the browser at all.
    """

    id: str = ""
    name: str = Field(default="", max_length=200)
    code: str = Field(default="", max_length=5000)
    stdin: str = Field(default="", max_length=10_000)
    expected_stdout: str = Field(default="", max_length=10_000)
    hidden: bool = False


class WebFiles(BaseModel):
    """The starter files of a web preview exercise."""

    html: str = Field(default="", max_length=20_000)
    css: str = Field(default="", max_length=20_000)
    js: str = Field(default="", max_length=20_000)


MAX_JSON_SCHEMA_CHARS = 20_000
MULTI_LANGUAGE_EXCLUDED: frozenset[str] = frozenset({"web", "validate"})


class CodeVariant(BaseModel):
    """The starter code, solution and tests of one language of a code block."""

    starter_code: str = Field(default="", max_length=20_000)
    solution: str = Field(default="", max_length=20_000)
    tests: list[CodeTest] = Field(default_factory=list, max_length=30)


class CodeBlock(BaseModel):
    """A runnable code panel: a runtime profile, starter code, a solution and tests.

    ``time_limit_ms`` and ``memory_mb`` take the runtime's defaults when omitted
    and may not exceed its maximums. ``grading="isolated"`` (server-side, private
    tests) is allowed only for runtimes that support it.

    ``languages`` (optional) lets the learner pick one of several runtimes;
    ``runtime`` is the default and always one of them. ``variants`` holds the
    starter code, solution and tests of the other languages; the default
    language keeps the block's own ``starter``, ``solution`` and ``tests`` unless
    a variant overrides them. A block without ``languages`` has one language.
    """

    id: str = ""
    type: Literal["code"] = "code"
    runtime: CodeRuntime = "python"
    instructions: str = Field(default="", max_length=5000)
    starter: str = Field(default="", max_length=20_000)
    solution: str = Field(default="", max_length=20_000)
    tests: list[CodeTest] = Field(default_factory=list, max_length=30)
    stdin_sample: str = Field(default="", max_length=10_000)
    time_limit_ms: int = Field(default=5000, ge=MIN_TIME_LIMIT_MS, le=MAX_TIME_LIMIT_MS)
    memory_mb: int = Field(default=256, ge=MIN_MEMORY_MB, le=MAX_MEMORY_MB)
    grading: CodeGrading = "browser"
    graded: bool = False
    validate_format: ValidateFormat | None = None
    json_schema: dict[str, Any] | None = None
    web_files: WebFiles | None = None
    languages: list[CodeRuntime] = Field(default_factory=list, max_length=8)
    variants: dict[str, CodeVariant] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _runtime_rules(self) -> "CodeBlock":
        """Apply the runtime's defaults, limits and runtime-specific fields."""
        profile = runtime(self.runtime)
        if "time_limit_ms" not in self.model_fields_set:
            self.time_limit_ms = profile.default_time_limit_ms
        if "memory_mb" not in self.model_fields_set:
            self.memory_mb = profile.default_memory_mb
        check_limits(self.runtime, self.time_limit_ms, self.memory_mb)
        if self.grading == "isolated" and not profile.isolated:
            raise ValueError(f"{self.runtime} code can only be graded in the browser")
        if self.runtime == "validate":
            self.validate_format = self.validate_format or "json"
            if self.json_schema is not None:
                size = len(json.dumps(self.json_schema, ensure_ascii=False))
                if size > MAX_JSON_SCHEMA_CHARS:
                    raise ValueError("json_schema is too large")
        else:
            self.validate_format = None
            self.json_schema = None
        if self.runtime == "web":
            self.web_files = self.web_files or WebFiles()
        else:
            self.web_files = None
        self._language_rules()
        return self

    def _language_rules(self) -> None:
        """Keep ``runtime`` first in ``languages`` and drop unknown variants."""
        if not self.languages:
            self.variants = {}
            return
        languages = list(dict.fromkeys([self.runtime, *self.languages]))
        if len(languages) > 1:
            for name in languages:
                if name in MULTI_LANGUAGE_EXCLUDED:
                    raise ValueError(f"{name} code cannot have several languages")
                check_limits(name, self.time_limit_ms, self.memory_mb)
                if self.grading == "isolated" and not runtime(name).isolated:
                    raise ValueError(f"{name} code can only be graded in the browser")
        self.languages = languages
        self.variants = {k: v for k, v in self.variants.items() if k in languages}

    def allowed_languages(self) -> list[str]:
        """Return the languages a learner may pick; the default comes first."""
        return list(self.languages) if self.languages else [self.runtime]

    def tests_for(self, language: str) -> list[CodeTest]:
        """Return the tests of ``language`` (the block's own for the default)."""
        variant = self.variants.get(language)
        if variant is not None and (variant.tests or language != self.runtime):
            return variant.tests
        return self.tests if language == self.runtime else []

    def starter_for(self, language: str) -> str:
        """Return the starter code of ``language``."""
        variant = self.variants.get(language)
        if variant is not None and (variant.starter_code or language != self.runtime):
            return variant.starter_code
        return self.starter if language == self.runtime else ""


HtmlSource = Literal["upload", "embed"]


class HtmlBlock(BaseModel):
    """A custom HTML widget: an uploaded package served sandboxed, or an embed.

    ``source="embed"`` frames an approved provider page (``embed_url``, stored
    normalised); ``source="upload"`` serves the package, which may frame only the
    approved origins listed in ``allowed_sources``.
    """

    id: str = ""
    type: Literal["html"] = "html"
    title: str = Field(default="", max_length=200)
    source: HtmlSource = "upload"
    package_id: str = Field(default="", max_length=36)
    entry: Literal["index.html"] = "index.html"
    embed_url: str = Field(default="", max_length=2000)
    allowed_sources: list[str] = Field(default_factory=list, max_length=10)
    height_px: int = Field(default=600, ge=200, le=2000)
    allow_fullscreen: bool = False
    graded: bool = False

    @model_validator(mode="after")
    def _source_fields(self) -> "HtmlBlock":
        """Normalise the embed URL or check the package id and allowed sources."""
        try:
            if self.source == "embed":
                embed = normalize_embed(self.embed_url, allow_custom=True)
                self.embed_url = embed.embed_url
                self.package_id = ""
                self.allowed_sources = []
                self.graded = False
                return self
            origins = [normalize_frame_origin(o) for o in self.allowed_sources]
        except EmbedUrlError as exc:
            raise ValueError(str(exc)) from exc
        self.allowed_sources = sorted(set(origins))
        self.embed_url = ""
        if self.package_id:
            _check_uuid(self.package_id, "html package_id must be a UUID")
        return self


AiReviewTemplate = Literal[
    "review_table", "rubric_checklist", "strengths_cards", "image_gallery"
]
AiReviewFileKind = Literal["pdf", "docx", "pptx", "image", "text"]


class AiReviewCriterion(BaseModel):
    """One row of the review: a criterion, what it means and its top score."""

    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=1000)
    max_score: float = Field(default=10, ge=0, le=100)


class AiReviewFile(BaseModel):
    """A reference file the teacher uploaded; its text is never shown to students."""

    file_id: str = Field(max_length=36)
    name: str = Field(default="", max_length=200)

    @model_validator(mode="after")
    def _file_id(self) -> "AiReviewFile":
        """The file id is a UUID of the files module."""
        try:
            UUID(self.file_id)
        except ValueError as exc:
            raise ValueError("ai_review file_id must be a UUID") from exc
        return self


class AiReviewBlock(BaseModel):
    """An AI reviewer of a student's work (intermediate project review).

    Only ``title``, ``instructions_public``, ``max_submissions``, ``accepted_types``
    and the template name reach students; the prompt, files, private topics and
    criteria descriptions stay on the server.
    """

    id: str = ""
    type: Literal["ai_review"] = "ai_review"
    title: str = Field(default="", max_length=200)
    instructions_public: str = Field(default="", max_length=10_000)
    teacher_prompt: str = Field(default="", max_length=10_000)
    output_template: AiReviewTemplate = "review_table"
    criteria: list[AiReviewCriterion] = Field(default_factory=list, max_length=20)
    use_course_materials: bool = True
    reference_files: list[AiReviewFile] = Field(default_factory=list, max_length=10)
    web_search: bool = False
    external_sources: bool = False
    """The reviewer may read public GitHub and Google Drive links in the work."""
    private_topics: list[Annotated[str, Field(max_length=200)]] = Field(
        default_factory=list, max_length=30
    )
    max_submissions: int = Field(default=3, ge=1, le=20)
    pass_threshold_pct: int = Field(default=60, ge=0, le=100)
    """The share of the criteria's top scores a review needs to pass the block."""
    accepted_types: list[AiReviewFileKind] = Field(
        default_factory=lambda: list[AiReviewFileKind](
            ["pdf", "docx", "image", "text"]
        ),
        min_length=1,
    )


Block = Annotated[
    TextBlock
    | VideoBlock
    | TestBlock
    | FlashcardsBlock
    | H5PBlock
    | InteractiveVideoBlock
    | ExamBlock
    | CodeBlock
    | HtmlBlock
    | AiReviewBlock,
    Field(discriminator="type"),
]


Identified = (
    TextBlock
    | VideoBlock
    | TestBlock
    | FlashcardsBlock
    | H5PBlock
    | InteractiveVideoBlock
    | ExamBlock
    | CodeBlock
    | HtmlBlock
    | AiReviewBlock
    | ExamSection
    | ExamModule
    | CodeTest
    | Interaction
    | Question
    | Option
    | Card
    | Pair
    | Blank
)


class StepContent(BaseModel):
    """Title and blocks of a step (``CourseStep.draft``, ``StepRevision.content``)."""

    title: str
    blocks: list[Block] = Field(default_factory=list)


def canonical_hash(content: StepContent) -> str:
    """Return the SHA-256 of the canonical JSON (sorted keys) of the content."""
    data = content.model_dump(mode="json")
    canonical = json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _question_items(questions: list[Question]) -> Iterator[Identified]:
    """Yield questions with their options, pairs and blanks."""
    for question in questions:
        yield question
        yield from question.options or []
        yield from question.pairs or []
        yield from question.blanks or []


def _exam_items(block: ExamBlock) -> Iterator[Identified]:
    """Yield the sections, modules and questions of an exam."""
    for section in block.sections:
        yield section
        for module in section.modules:
            yield module
            yield from _question_items(module.questions)


def _code_items(block: CodeBlock) -> Iterator[Identified]:
    """Yield the tests of a code block and of its language variants."""
    yield from block.tests
    for variant in block.variants.values():
        yield from variant.tests


def _items(content: StepContent) -> Iterator[Identified]:
    """Yield every element that carries an id: blocks, questions, options, cards."""
    for block in content.blocks:
        yield block
        if isinstance(block, TestBlock):
            yield from _question_items(block.questions)
        elif isinstance(block, ExamBlock):
            yield from _exam_items(block)
        elif isinstance(block, CodeBlock):
            yield from _code_items(block)
        elif isinstance(block, FlashcardsBlock):
            yield from block.cards
        elif isinstance(block, InteractiveVideoBlock):
            for interaction in block.interactions:
                yield interaction
                yield from interaction.options


def assign_ids(content: StepContent, existing_ids: set[str]) -> StepContent:
    """Return a copy where every element has a server-assigned, unique id.

    Elements with an id in ``existing_ids`` keep it. Elements without an id (the
    empty string counts as none: MCP clients send ``""`` for new items), or with
    an id the server never issued, get a fresh 8-character random id.

    Raises:
        ValueError: The same id is used twice inside the content.
    """
    result = copy.deepcopy(content)
    seen: set[str] = set()
    for item in _items(result):
        if not item.id:
            continue
        if item.id in seen:
            raise ValueError(f"duplicate id in step content: {item.id}")
        seen.add(item.id)
    taken = set(existing_ids) | seen
    for item in _items(result):
        if not item.id or item.id not in existing_ids:
            item.id = _new_id(taken)
    return result


def _new_id(taken: set[str]) -> str:
    """Return a random 8-character id that is not in ``taken`` and remember it."""
    while True:
        candidate = secrets.token_urlsafe(6)
        if candidate not in taken:
            taken.add(candidate)
            return candidate
