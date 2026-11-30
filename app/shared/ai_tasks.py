"""Catalog of the language model tasks: one name for each place that calls a model.

Modules ask for a task (`settings.ai_profile(AiTask.STUDIO_QUIZ)`) and never for a
model name. The settings (`AI__DEFAULT__*` and `AI__TASKS__<TASK>__*`) decide which
model, temperature, limits and routing the task gets; this file only lists the tasks
and what is special about each one.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Final, Literal

from app.shared.contracts.ai import LlmTuning, ReasoningEffort

DataCollection = Literal["deny", "allow"]
Modality = Literal["text", "image", "audio", "video", "pdf"]
ALL_MODALITIES: tuple[Modality, ...] = ("text", "image", "audio", "video", "pdf")

SMART_MODEL: Final = "google/gemini-3.8-flash"
# Repairs broken OpenUI blocks: the cheapest Qwen coder on OpenRouter (2026-10; the
# 2.5 7B coder is not listed there), about USD 0.07 / 0.28 per 1M tokens.
OPENUI_REPAIR_MODEL: Final = "qwen/qwen3-coder-30b-a3b-instruct"
# Notebook guides, summaries, labels and Studio outputs: the Claude Haiku 5.5 JSON
# outputs scored best in the 2026-10 studio bench (ru, thin and long sources) at a
# tenth of the price of Haiku 4.5; reasoning is switched off for them (below).
NOTEBOOK_MODEL: Final = "anthropic/claude-haiku-5.5"
# The lead agent of the full application review merges seven section reports.
APP_REVIEW_LEAD_MODEL: Final = "anthropic/claude-sonnet-5.5"
# The smart tier: Gemini 3.8 Flash at `low` effort (benchmarked: no reasoning tokens,
# good answers) costs about 7.5x Claude Haiku 5.5, so one smart token counts 8x.
SMART_REASONING: Final = "low"
SMART_BUDGET_WEIGHT: Final = 8
# Vectors for meaning-based retrieval: multilingual
# (Uzbek Latin and Cyrillic, Russian, English), 32k context, USD 0.02 per 1M tokens.
TRANSLATE_MODEL: Final = "google/gemini-3.5-flash-lite"  # cheap; a few words per call
# Retrieval planning, query splitting and faithfulness checks: short JSON verdicts.
CHEAP_MODEL: Final = TRANSLATE_MODEL
# Summaries of older chat turns: the cheapest configured chat model.
COMPACT_MODEL: Final = TRANSLATE_MODEL
# Reads images and audio (Gemini Flash-Lite class): describes gathered media cheaply.
MEDIA_MODEL: Final = "google/gemini-3.5-flash-lite"
# OpenRouter audio endpoints (admission voice answers): cheap Gemini speech models.
SPEECH_TO_TEXT_MODEL: Final = "google/gemini-3.5-transcribe"
TEXT_TO_SPEECH_MODEL: Final = "google/gemini-3.8-flash-lite-tts"
EMBEDDING_MODEL: Final = "qwen/qwen3-embedding-4b"
EMBEDDING_DIMENSIONS: Final = 1024  # must equal the `vectors.embeddings` column size
EMBEDDING_BATCH_SIZE: Final = 32
# Qwen3-Embedding reads a task line before a question (not before a passage).
EMBEDDING_QUERY_PREFIX: Final = (
    "Instruct: Given a student question, retrieve the study material passage "
    "that answers it\nQuery: "
)


class AiTask(StrEnum):
    """Everything an LLM is asked to do. The value is the key in the environment."""

    STUDENT_CHAT = "student_chat"
    STUDENT_CHAT_SMART = "student_chat_smart"
    ADMIN_CHAT = "admin_chat"
    GUEST_CHAT = "guest_chat"
    CHAT_SUMMARY = "chat_summary"
    CONTEXT_COMPACT = "context_compact"
    NOTEBOOK_CHAT = "notebook_chat"
    SOURCE_GUIDE = "source_guide"
    SOURCE_VISION_EXTRACT = "source_vision_extract"
    NOTEBOOK_SUMMARY = "notebook_summary"
    SOURCE_LABELS = "source_labels"
    STUDIO_REPORT = "studio_report"
    STUDIO_MIND_MAP = "studio_mind_map"
    STUDIO_FLASHCARDS = "studio_flashcards"
    STUDIO_QUIZ = "studio_quiz"
    STUDIO_DATA_TABLE = "studio_data_table"
    STUDIO_SLIDES = "studio_slides"
    STUDIO_SLIDES_REVISE = "studio_slides_revise"
    STUDIO_INFOGRAPHIC = "studio_infographic"
    STUDIO_EXERCISE = "studio_exercise"
    EXERCISE_FEEDBACK = "exercise_feedback"
    LMS_AUTHORING = "lms_authoring"
    LMS_AI_REVIEW = "lms_ai_review"
    LMS_TUTOR = "lms_tutor"
    LMS_VIDEO_CHECKS = "lms_video_checks"
    LMS_BADGE_DRAFT = "lms_badge_draft"
    LMS_TRANSLATION = "lms_translation"
    WEB_SEARCH = "web_search"
    DISCOVER = "discover"
    SUBJECT_TRANSLATE = "subject_translate"
    EMBEDDING = "embedding"
    RETRIEVAL_PLAN = "retrieval_plan"
    QUERY_DECOMPOSE = "query_decompose"
    STUDIO_FAITHFULNESS = "studio_faithfulness"
    STUDIO_SOURCE_PROFILE = "studio_source_profile"
    STUDIO_ASSESSMENT_PLAN = "studio_assessment_plan"
    STUDIO_ITEM_VERIFY = "studio_item_verify"
    WEB_MATERIAL_TRIAGE = "web_material_triage"
    MEDIA_DESCRIBE = "media_describe"
    OPENUI_REPAIR = "openui_repair"
    VOICE_TRANSCRIBE = "voice_transcribe"
    TEACHER_QUESTIONS = "teacher_questions"
    TEACHER_HANDOUT = "teacher_handout"
    TEACHER_WORK_CHECK = "teacher_work_check"
    TEACHER_AI_CHECK = "teacher_ai_check"
    TEACHER_LESSON_PLAN = "teacher_lesson_plan"
    ADMIT_PROFILE_WORDS = "admit_profile_words"
    ADMIT_ITEM_INTERVIEW = "admit_item_interview"
    ADMIT_ITEM_REVIEW = "admit_item_review"
    ADMIT_ACTIVITY_GRADE = "admit_activity_grade"
    ADMIT_ITEM_REWRITE_FIX = "admit_item_rewrite_fix"
    ADMIT_ESSAY_REVIEW = "admit_essay_review"
    ADMIT_ESSAY_UNI_REVIEW = "admit_essay_uni_review"
    ADMIT_ESSAY_PRACTICE = "admit_essay_practice"
    ADMIT_ESSAY_DEEP_READ = "admit_essay_deep_read"
    ADMIT_PROMPT_GROUP_LABEL = "admit_prompt_group_label"
    ADMIT_ALIGNMENT_MAP = "admit_alignment_map"
    ADMIT_ALIGNMENT_REFRESH = "admit_alignment_refresh"
    ADMIT_PROOF_EXTRACT = "admit_proof_extract"
    ADMIT_UNIVERSITY_RESEARCH = "admit_university_research"
    ADMIT_CATALOG_RESEARCH = "admit_catalog_research"
    ADMIT_FOCUSES_RESEARCH = "admit_focuses_research"
    ADMIT_GOAL_PLAN = "admit_goal_plan"
    ADMIT_CAREER_PROFESSIONS = "admit_career_professions"
    ADMIT_PROFESSION_FILL = "admit_profession_fill"
    ADMIT_CAREER_MAJORS = "admit_career_majors"
    ADMIT_CAREER_SPIKE = "admit_career_spike"
    ADMIT_UNI_ADVICE = "admit_uni_advice"
    ADMIT_FIT_ANALYSIS = "admit_fit_analysis"
    ADMIT_LIST_SUGGEST = "admit_list_suggest"
    ADMIT_LIST_BRIEF = "admit_list_brief"
    ADMIT_TASKS_SUGGEST = "admit_tasks_suggest"
    ADMIT_ASSISTANT = "admit_assistant"
    ADMIT_VOICE_TRANSCRIBE = "admit_voice_transcribe"
    ADMIT_QUESTION_SPEECH = "admit_question_speech"
    ADMIT_ESSAY_COACH = "admit_essay_coach"
    ADMIT_OPPORTUNITY_INTAKE = "admit_opportunity_intake"
    ADMIT_OPPORTUNITY_PLAN = "admit_opportunity_plan"
    ADMIT_PROJECT_IDEAS = "admit_project_ideas"
    ADMIT_VOICE_FILL = "admit_voice_fill"
    ADMIT_APP_REVIEW_PROFILE = "admit_app_review_profile"
    ADMIT_APP_REVIEW_ACTIVITIES = "admit_app_review_activities"
    ADMIT_APP_REVIEW_ALIGNMENT = "admit_app_review_alignment"
    ADMIT_APP_REVIEW_ESSAYS = "admit_app_review_essays"
    ADMIT_APP_REVIEW_ACADEMICS = "admit_app_review_academics"
    ADMIT_APP_REVIEW_UNIVERSITIES = "admit_app_review_universities"
    ADMIT_APP_REVIEW_READINESS = "admit_app_review_readiness"
    ADMIT_APP_REVIEW_LEAD = "admit_app_review_lead"


@dataclass(frozen=True, slots=True)
class TaskSpec:
    """What the code knows about a task before any configuration.

    A value set here beats `AI__DEFAULT__*` and loses to `AI__TASKS__<TASK>__*`.
    """

    group: Literal[
        "assistant", "notebooks", "lms", "search", "retrieval", "academic", "admission"
    ]
    summary: str
    model: str | None = None  # None: the default model
    budget_weight: int | None = None  # None: the default weight
    data_collection: DataCollection | None = None  # None: the default
    reasoning_effort: ReasoningEffort | None = None  # None: the default
    # Embedding tasks only (see `AiTask.EMBEDDING`):
    dimensions: int | None = None
    batch_size: int | None = None
    query_prefix: str | None = None
    document_prefix: str | None = None
    # True: the prompt holds a student's private writing (admission profile, essays):
    # the gateway never logs it and routes only to providers that do not keep data.
    private_content: bool = False


_PRIVATE: Final = "deny"  # students' own documents never go to providers that train
# Notebook outputs are JSON with a tight answer budget: models that reason by
# default (Claude 5.5, GPT-5.x) would spend it on thinking, so reasoning is off
# unless a task sets `AI__TASKS__<TASK>__REASONING_EFFORT`.
_NO_REASONING: Final = "none"


def _admission(
    summary: str, *, model: str, budget_weight: int, reasoning_effort: ReasoningEffort
) -> TaskSpec:
    """An admission task: private writing, never kept by the provider."""
    return TaskSpec(
        "admission",
        summary,
        model=model,
        budget_weight=budget_weight,
        data_collection=_PRIVATE,
        reasoning_effort=reasoning_effort,
        private_content=True,
    )


TASK_SPECS: Final[dict[AiTask, TaskSpec]] = {
    AiTask.ADMIT_CAREER_PROFESSIONS: _admission(
        "Admission: professions that fit an applicant's interests and activities.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_PROFESSION_FILL: _admission(
        "Admission: fills the card of a profession the student typed in.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_CAREER_MAJORS: _admission(
        "Admission: ranks majors and minors of the taxonomy by fit.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_CAREER_SPIKE: _admission(
        "Admission: one primary spike with evidence from activities and gaps.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_UNI_ADVICE: _admission(
        "Admission: questions, academic and activity advice for one university.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_FIT_ANALYSIS: _admission(
        "Admission: quick compact analysis of the fit ring of one university.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_LIST_SUGGEST: _admission(
        "Admission: suggests reach, target and safety universities for the list.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_LIST_BRIEF: _admission(
        "Admission: a written brief on the balance of the university list.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_TASKS_SUGGEST: _admission(
        "Admission: suggests actionable tasks with steps and links.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_ASSISTANT: _admission(
        "Admission: the student's assistant in the AI chats; reads the application, "
        "searches the FAQ and suggests courses, opportunities and universities.",
        model=SMART_MODEL,
        budget_weight=SMART_BUDGET_WEIGHT,
        reasoning_effort=SMART_REASONING,
    ),
    AiTask.ADMIT_VOICE_TRANSCRIBE: _admission(
        "Admission: speech to text of a spoken answer; the recording is never "
        "stored.",
        model=SPEECH_TO_TEXT_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_QUESTION_SPEECH: _admission(
        "Admission: reads a career question aloud; the audio is never stored.",
        model=TEXT_TO_SPEECH_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.STUDENT_CHAT: TaskSpec(
        "assistant", "Student assistant, fast tier (the default of a new chat)."
    ),
    AiTask.STUDENT_CHAT_SMART: TaskSpec(
        "assistant",
        "Student assistant, smart tier. Ships with a larger model and counts "
        f"{SMART_BUDGET_WEIGHT}x against the token budget; a few requests a week.",
        model=SMART_MODEL,
        budget_weight=SMART_BUDGET_WEIGHT,
        reasoning_effort=SMART_REASONING,
    ),
    AiTask.ADMIN_CHAT: TaskSpec("assistant", "Administration assistant."),
    AiTask.GUEST_CHAT: TaskSpec(
        "assistant",
        "Telegram guest assistant (parents, applicants): public knowledge only.",
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.CHAT_SUMMARY: TaskSpec(
        "assistant", "Short summary of the older messages of a long assistant chat."
    ),
    AiTask.CONTEXT_COMPACT: TaskSpec(
        "assistant",
        "Context compaction: a short summary of the older turns of a long notebook "
        "chat, cached per chat so it is not made again each turn. The cheapest model.",
        model=COMPACT_MODEL,
        data_collection=_PRIVATE,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.NOTEBOOK_CHAT: TaskSpec(
        "notebooks",
        "Grounded notebook chat (answers with citations).",
        data_collection=_PRIVATE,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.SOURCE_GUIDE: TaskSpec(
        "notebooks",
        "Source guide: summary, key topics and questions of one source.",
        data_collection=_PRIVATE,
        model=NOTEBOOK_MODEL,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.SOURCE_VISION_EXTRACT: TaskSpec(
        "notebooks",
        "Reads a scanned PDF or an image with no text layer (re-read of a source).",
        data_collection=_PRIVATE,
        model=SMART_MODEL,
        budget_weight=SMART_BUDGET_WEIGHT,
        reasoning_effort=SMART_REASONING,
    ),
    AiTask.NOTEBOOK_SUMMARY: TaskSpec(
        "notebooks",
        "Summary and key topics of a whole notebook.",
        data_collection=_PRIVATE,
        model=NOTEBOOK_MODEL,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.SOURCE_LABELS: TaskSpec(
        "notebooks",
        "Auto labels: topic labels of a notebook's sources and which source gets "
        "which (titles, key topics and short summaries only).",
        data_collection=_PRIVATE,
        model=NOTEBOOK_MODEL,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.STUDIO_REPORT: TaskSpec(
        "notebooks",
        "Studio report or conspect (Markdown).",
        data_collection=_PRIVATE,
        model=NOTEBOOK_MODEL,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.STUDIO_MIND_MAP: TaskSpec(
        "notebooks",
        "Studio mind map.",
        data_collection=_PRIVATE,
        model=NOTEBOOK_MODEL,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.STUDIO_FLASHCARDS: TaskSpec(
        "notebooks",
        "Studio flash cards.",
        data_collection=_PRIVATE,
        model=NOTEBOOK_MODEL,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.STUDIO_QUIZ: TaskSpec(
        "notebooks",
        "Studio quiz.",
        data_collection=_PRIVATE,
        model=NOTEBOOK_MODEL,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.STUDIO_DATA_TABLE: TaskSpec(
        "notebooks",
        "Studio data table.",
        data_collection=_PRIVATE,
        model=NOTEBOOK_MODEL,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.STUDIO_SLIDES: TaskSpec(
        "notebooks",
        "Studio slide deck.",
        data_collection=_PRIVATE,
        model=NOTEBOOK_MODEL,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.STUDIO_SLIDES_REVISE: TaskSpec(
        "notebooks",
        "Revision of some slides of a deck (no sources, only the deck).",
        data_collection=_PRIVATE,
        model=NOTEBOOK_MODEL,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.STUDIO_INFOGRAPHIC: TaskSpec(
        "notebooks",
        "Studio infographic.",
        data_collection=_PRIVATE,
        model=NOTEBOOK_MODEL,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.STUDIO_EXERCISE: TaskSpec(
        "notebooks",
        "Studio exercise: a practice set (IELTS, SAT, AP style) with an original "
        "passage written from the sources and questions of several types.",
        data_collection=_PRIVATE,
        model=NOTEBOOK_MODEL,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.EXERCISE_FEEDBACK: TaskSpec(
        "notebooks",
        "Feedback on a student's essay or free response of a Studio exercise, "
        "against its rubric (the task, the rubric and the answer are sent); the "
        "student asks for it explicitly.",
        model=CHEAP_MODEL,
        data_collection=_PRIVATE,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.LMS_AUTHORING: TaskSpec(
        "lms", "The course author assistant (lms_author chats in a course workspace)."
    ),
    AiTask.LMS_AI_REVIEW: TaskSpec(
        "lms",
        "AI review of a student's work in a course step: clarifying questions, then "
        "a review against the teacher's criteria (the teacher's prompt and files "
        "are private).",
        data_collection=_PRIVATE,
        reasoning_effort=_NO_REASONING,
        private_content=True,
    ),
    AiTask.LMS_TUTOR: TaskSpec(
        "lms",
        "'Ask about this lesson': a Socratic tutor grounded in the step and its "
        "course; hints and guiding questions, never the answers of tests.",
        data_collection=_PRIVATE,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.LMS_VIDEO_CHECKS: TaskSpec(
        "lms",
        "Pause-and-predict checks every 2-3 minutes of a video transcript, and "
        "recap flash cards, for the author to edit.",
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.LMS_BADGE_DRAFT: TaskSpec(
        "lms",
        "A teacher describes a badge in words; the model picks a template and "
        "writes its names in uz, ru and en.",
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.LMS_TRANSLATION: TaskSpec(
        "lms",
        "Drafts translations of course content (uz, ru, en) for the teacher to "
        "review; HTML fields keep their tags.",
        private_content=True,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.TEACHER_QUESTIONS: TaskSpec(
        "assistant",
        "Teacher tools (MCP): questions with an answer key on a topic, from the "
        "teacher's own materials when given.",
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.TEACHER_HANDOUT: TaskSpec(
        "assistant",
        "Teacher tools (MCP): a classroom handout in Markdown, saved as a DOCX.",
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.TEACHER_WORK_CHECK: TaskSpec(
        "assistant",
        "Teacher tools (MCP): feedback and a suggested mark for a student's work "
        "against the teacher's rubric (the work is sent to the model).",
        data_collection=_PRIVATE,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.TEACHER_AI_CHECK: TaskSpec(
        "assistant",
        "Teacher tools (MCP): an estimate of whether a student's text was written "
        "by an AI (the text is sent to the model); never proof.",
        data_collection=_PRIVATE,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.TEACHER_LESSON_PLAN: TaskSpec(
        "assistant",
        "Teacher tools (MCP): fills the teacher's own DOCX lesson plan template "
        "section by section from the topics and materials.",
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.WEB_SEARCH: TaskSpec(
        "search",
        "Web search for a chat message: one Exa search, no model call (only the "
        "question is sent to Exa). The task keeps its name for the quota and budgets.",
    ),
    AiTask.DISCOVER: TaskSpec(
        "search",
        "Discover sources: the plan of a deep run (its queries) and the ranking with "
        "one-line reasons of the pages Exa found. The searches are Exa's, not model "
        "calls; the model call uses the default model.",
        data_collection=_PRIVATE,
    ),
    AiTask.SUBJECT_TRANSLATE: TaskSpec(
        "academic",
        "Subject names: translates the missing uz, ru or en names of an EMIS subject "
        "from the names it has (only the names are sent, no personal data).",
        model=TRANSLATE_MODEL,
    ),
    AiTask.EMBEDDING: TaskSpec(
        "retrieval",
        "Embeddings: vectors of passages and questions for search by meaning "
        "(FEATURES__VECTOR_SEARCH). Not a chat model: temperature and fallbacks do "
        "not apply, because vectors of two models cannot be compared.",
        model=EMBEDDING_MODEL,
        data_collection=_PRIVATE,
        dimensions=EMBEDDING_DIMENSIONS,
        batch_size=EMBEDDING_BATCH_SIZE,
        query_prefix=EMBEDDING_QUERY_PREFIX,
    ),
    AiTask.RETRIEVAL_PLAN: TaskSpec(
        "notebooks",
        "Multi-hop retrieval: whether the passages found for a notebook chat "
        "question suffice, and follow-up queries for what is missing.",
        model=CHEAP_MODEL,
        data_collection=_PRIVATE,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.QUERY_DECOMPOSE: TaskSpec(
        "notebooks",
        "Query decomposition: splits a complex notebook chat question into "
        "sub-questions that are retrieved one by one (only the question is sent).",
        model=CHEAP_MODEL,
        data_collection=_PRIVATE,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.STUDIO_FAITHFULNESS: TaskSpec(
        "notebooks",
        "Faithfulness check of a Studio output against its sources.",
        model=CHEAP_MODEL,
        data_collection=_PRIVATE,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.STUDIO_SOURCE_PROFILE: TaskSpec(
        "notebooks",
        "Quiz and flash card planning: what each selected source is (vocabulary "
        "list, problem set, reading passages...), its subject and domains (the "
        "beginning of each source is sent).",
        model=CHEAP_MODEL,
        data_collection=_PRIVATE,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.STUDIO_ASSESSMENT_PLAN: TaskSpec(
        "notebooks",
        "Quiz and flash card blueprint: one slot per item (template, domain, "
        "difficulty, source); code keeps the exact count and the template quota.",
        model=CHEAP_MODEL,
        data_collection=_PRIVATE,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.STUDIO_ITEM_VERIFY: TaskSpec(
        "notebooks",
        "Quiz and flash card self-check: solves each item without the sources and "
        "rejects items that need unseen text or have no single answer.",
        model=CHEAP_MODEL,
        data_collection=_PRIVATE,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.WEB_MATERIAL_TRIAGE: TaskSpec(
        "notebooks",
        "Web materials triage: keeps only the substantive educational files and images "
        "linked from a web source (title, URL, nearby text; images are looked at).",
        model=CHEAP_MODEL,
        data_collection=_PRIVATE,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.OPENUI_REPAIR: TaskSpec(
        "assistant",
        "Fixes an OpenUI block of a chat answer that failed validation (the block "
        "and its errors only); a tiny coder model, a small answer, no reasoning.",
        model=OPENUI_REPAIR_MODEL,
        data_collection=_PRIVATE,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.MEDIA_DESCRIBE: TaskSpec(
        "notebooks",
        "Media reading: describes a gathered image and transcribes gathered audio so "
        "they can be searched and cited (a vision and audio model).",
        model=MEDIA_MODEL,
        data_collection=_PRIVATE,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.VOICE_TRANSCRIBE: TaskSpec(
        "assistant",
        "Speech to text for the chat input: one short recording of the student's "
        "voice, transcribed and never stored (an audio model).",
        model=MEDIA_MODEL,
        data_collection=_PRIVATE,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_PROFILE_WORDS: _admission(
        "Admission: suggests the applicant's three profile words.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_ITEM_INTERVIEW: _admission(
        "Admission: interview questions that draw out an activity's facts.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_ITEM_REVIEW: _admission(
        "Admission: rubric review of one activity or honor description.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_ACTIVITY_GRADE: _admission(
        "Admission: A-E grade and tip for an activity or honor title and description.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_ITEM_REWRITE_FIX: _admission(
        "Admission: shortens a description to the character limit.",
        model=TRANSLATE_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_ESSAY_REVIEW: _admission(
        "Admission: base essay review on its own (never rewrites the essay).",
        model=SMART_MODEL,
        budget_weight=SMART_BUDGET_WEIGHT,
        reasoning_effort=SMART_REASONING,
    ),
    AiTask.ADMIT_ESSAY_UNI_REVIEW: _admission(
        "Admission: fit of an essay with one university's sourced goals.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_ESSAY_PRACTICE: _admission(
        "Admission: creative-writing evaluation of one daily practice entry.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_PROMPT_GROUP_LABEL: _admission(
        "Admission: short ru/en/uz names of essay prompt groups (public prompts).",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_ESSAY_DEEP_READ: _admission(
        "Admission: paragraph by paragraph reading of an essay and its uniqueness.",
        model=SMART_MODEL,
        budget_weight=SMART_BUDGET_WEIGHT,
        reasoning_effort=SMART_REASONING,
    ),
    AiTask.ADMIT_ALIGNMENT_MAP: _admission(
        "Admission: maps profile words to activities, essays and the list.",
        model=SMART_MODEL,
        budget_weight=SMART_BUDGET_WEIGHT,
        reasoning_effort=SMART_REASONING,
    ),
    AiTask.ADMIT_ALIGNMENT_REFRESH: _admission(
        "Admission: cheap refresh of the alignment map after an edit.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_PROOF_EXTRACT: _admission(
        "Admission: extracts claims from a proof page or file.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_CATALOG_RESEARCH: _admission(
        "Admission: subject rankings and experience ratings of a university, "
        "from web pages.",
        model=SMART_MODEL,
        budget_weight=SMART_BUDGET_WEIGHT,
        reasoning_effort=SMART_REASONING,
    ),
    AiTask.ADMIT_FOCUSES_RESEARCH: _admission(
        "Admission: what a university says it looks for, quoted from its own "
        "site pages.",
        model=SMART_MODEL,
        budget_weight=SMART_BUDGET_WEIGHT,
        reasoning_effort=SMART_REASONING,
    ),
    AiTask.ADMIT_UNIVERSITY_RESEARCH: _admission(
        "Admission: staff research of a university with web search.",
        model=SMART_MODEL,
        budget_weight=SMART_BUDGET_WEIGHT,
        reasoning_effort=SMART_REASONING,
    ),
    AiTask.ADMIT_GOAL_PLAN: _admission(
        "Admission: milestone plan towards an applicant's goal.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_ESSAY_COACH: _admission(
        "Admission: essay coach (brainstorm, idea angles, outline, draft feedback).",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_OPPORTUNITY_INTAKE: _admission(
        "Admission: turns an event post sent to the bot into an opportunity draft.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_PROJECT_IDEAS: _admission(
        "Admission: project ideas a student can build, with analogs and first steps.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_VOICE_FILL: _admission(
        "Admission: turns a spoken answer into the values of a form's fields.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    AiTask.ADMIT_OPPORTUNITY_PLAN: _admission(
        "Admission: grade 9-12 plan of the opportunities a student saved.",
        model=NOTEBOOK_MODEL,
        budget_weight=1,
        reasoning_effort=_NO_REASONING,
    ),
    **{
        task: _admission(
            f"Admission: full application review, {area} section agent.",
            model=NOTEBOOK_MODEL,
            budget_weight=1,
            reasoning_effort=_NO_REASONING,
        )
        for task, area in (
            (AiTask.ADMIT_APP_REVIEW_PROFILE, "background answers"),
            (AiTask.ADMIT_APP_REVIEW_ACTIVITIES, "activities and honors"),
            (AiTask.ADMIT_APP_REVIEW_ALIGNMENT, "profile words alignment"),
            (AiTask.ADMIT_APP_REVIEW_ESSAYS, "essays"),
            (AiTask.ADMIT_APP_REVIEW_ACADEMICS, "courses and academics"),
            (AiTask.ADMIT_APP_REVIEW_UNIVERSITIES, "university list fit"),
            (AiTask.ADMIT_APP_REVIEW_READINESS, "documents and deadlines"),
        )
    },
    AiTask.ADMIT_APP_REVIEW_LEAD: _admission(
        "Admission: full application review, lead agent that merges the sections.",
        model=APP_REVIEW_LEAD_MODEL,
        budget_weight=4,
        reasoning_effort=SMART_REASONING,
    ),
}

ADMISSION_TASKS: Final = frozenset(
    task for task, spec in TASK_SPECS.items() if spec.group == "admission"
)

NOTEBOOK_TASKS: Final = frozenset(
    task for task, spec in TASK_SPECS.items() if spec.group == "notebooks"
)
# Notebook tasks that were the "light" model before tasks existed.
LIGHT_NOTEBOOK_TASKS: Final = frozenset(
    {AiTask.SOURCE_GUIDE, AiTask.NOTEBOOK_SUMMARY, AiTask.SOURCE_LABELS}
)


@dataclass(frozen=True, slots=True)
class ModelProfile:
    """The model and parameters one task runs with (see `Settings.ai_profile`)."""

    task: AiTask
    model: str
    temperature: float
    max_output_tokens: int | None  # None: the call site's own size
    reasoning_effort: ReasoningEffort | None
    fallbacks: tuple[str, ...]
    data_collection: DataCollection | None
    provider_order: tuple[str, ...]
    budget_weight: int
    # The kinds of input the model reads; a source of another kind is not sent to it.
    modalities: tuple[Modality, ...] = ALL_MODALITIES
    # Embedding tasks only; the values of any other task are unused.
    dimensions: int = EMBEDDING_DIMENSIONS
    batch_size: int = EMBEDDING_BATCH_SIZE
    query_prefix: str = ""
    document_prefix: str = ""
    # Environment choice of the connector (None: the code's default for the pipeline).
    connector_id: str | None = None

    @property
    def tuning(self) -> LlmTuning:
        """The part of the profile the gateway needs besides the model."""
        return LlmTuning(
            temperature=self.temperature,
            reasoning_effort=self.reasoning_effort,
            fallbacks=self.fallbacks,
            task=self.task.value,
        )

    def output_tokens(self, default: int) -> int:
        """The configured output limit, or the call site's own `default`."""
        return self.max_output_tokens or default

    def provider(self, **extra: Any) -> dict[str, Any] | None:  # OpenRouter's object
        """The OpenRouter `provider` routing object, or None when nothing is set.

        `extra` adds call-specific keys, e.g. `require_parameters=True`.
        """
        routing: dict[str, Any] = dict(extra)
        if self.data_collection is not None:
            routing["data_collection"] = self.data_collection
        if self.provider_order:
            routing["order"] = list(self.provider_order)
        return routing or None


class Pipeline(StrEnum):
    """The routing groups: an administrator routes a whole pipeline to a model."""

    CHAT = "chat"
    NOTEBOOKS = "notebooks"
    STUDIO = "studio"
    ADMISSION = "admission"
    TEACHER = "teacher"
    LMS = "lms"
    EMBEDDINGS = "embeddings"
    WEB_SEARCH = "web_search"
    VOICE = "voice"
    UTILITY = "utility"


PIPELINE_OF: Final[dict[AiTask, Pipeline]] = {
    AiTask.STUDENT_CHAT: Pipeline.CHAT,
    AiTask.STUDENT_CHAT_SMART: Pipeline.CHAT,
    AiTask.ADMIN_CHAT: Pipeline.CHAT,
    AiTask.GUEST_CHAT: Pipeline.CHAT,
    AiTask.DISCOVER: Pipeline.CHAT,
    AiTask.NOTEBOOK_CHAT: Pipeline.NOTEBOOKS,
    AiTask.SOURCE_GUIDE: Pipeline.NOTEBOOKS,
    AiTask.SOURCE_VISION_EXTRACT: Pipeline.NOTEBOOKS,
    AiTask.NOTEBOOK_SUMMARY: Pipeline.NOTEBOOKS,
    AiTask.SOURCE_LABELS: Pipeline.NOTEBOOKS,
    AiTask.MEDIA_DESCRIBE: Pipeline.NOTEBOOKS,
    AiTask.STUDIO_REPORT: Pipeline.STUDIO,
    AiTask.STUDIO_MIND_MAP: Pipeline.STUDIO,
    AiTask.STUDIO_FLASHCARDS: Pipeline.STUDIO,
    AiTask.STUDIO_QUIZ: Pipeline.STUDIO,
    AiTask.STUDIO_DATA_TABLE: Pipeline.STUDIO,
    AiTask.STUDIO_SLIDES: Pipeline.STUDIO,
    AiTask.STUDIO_SLIDES_REVISE: Pipeline.STUDIO,
    AiTask.STUDIO_INFOGRAPHIC: Pipeline.STUDIO,
    AiTask.STUDIO_EXERCISE: Pipeline.STUDIO,
    AiTask.STUDIO_FAITHFULNESS: Pipeline.STUDIO,
    AiTask.STUDIO_SOURCE_PROFILE: Pipeline.STUDIO,
    AiTask.STUDIO_ASSESSMENT_PLAN: Pipeline.STUDIO,
    AiTask.STUDIO_ITEM_VERIFY: Pipeline.STUDIO,
    AiTask.EXERCISE_FEEDBACK: Pipeline.STUDIO,
    AiTask.LMS_AUTHORING: Pipeline.LMS,
    AiTask.LMS_AI_REVIEW: Pipeline.LMS,
    AiTask.LMS_TUTOR: Pipeline.LMS,
    AiTask.LMS_VIDEO_CHECKS: Pipeline.LMS,
    AiTask.LMS_BADGE_DRAFT: Pipeline.LMS,
    AiTask.LMS_TRANSLATION: Pipeline.LMS,
    AiTask.EMBEDDING: Pipeline.EMBEDDINGS,
    AiTask.WEB_SEARCH: Pipeline.WEB_SEARCH,
    AiTask.VOICE_TRANSCRIBE: Pipeline.VOICE,
    AiTask.ADMIT_VOICE_TRANSCRIBE: Pipeline.VOICE,
    AiTask.ADMIT_QUESTION_SPEECH: Pipeline.VOICE,
    AiTask.CHAT_SUMMARY: Pipeline.UTILITY,
    AiTask.CONTEXT_COMPACT: Pipeline.UTILITY,
    AiTask.SUBJECT_TRANSLATE: Pipeline.UTILITY,
    AiTask.RETRIEVAL_PLAN: Pipeline.UTILITY,
    AiTask.QUERY_DECOMPOSE: Pipeline.UTILITY,
    AiTask.WEB_MATERIAL_TRIAGE: Pipeline.UTILITY,
    AiTask.OPENUI_REPAIR: Pipeline.UTILITY,
    AiTask.TEACHER_QUESTIONS: Pipeline.TEACHER,
    AiTask.TEACHER_HANDOUT: Pipeline.TEACHER,
    AiTask.TEACHER_WORK_CHECK: Pipeline.TEACHER,
    AiTask.TEACHER_AI_CHECK: Pipeline.TEACHER,
    AiTask.TEACHER_LESSON_PLAN: Pipeline.TEACHER,
}
PIPELINE_OF.update(
    {
        task: Pipeline.ADMISSION
        for task in AiTask
        if task.value.startswith("admit_") and task not in PIPELINE_OF
    }
)


def pipeline_of(task: AiTask) -> Pipeline:
    """Return the routing pipeline of a task."""
    return PIPELINE_OF[task]
