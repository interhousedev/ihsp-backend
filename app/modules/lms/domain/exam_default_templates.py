"""Built-in exam templates (SAT and AP, desktop and mobile).

They are used while no administrator template of the kind and device is stored.
SAT follows the digital SAT layout: on a desktop the passage and the question sit
side by side with a draggable divider; on a phone the passage is a collapsible
block above the question. The question bar has the number, "Mark for review",
"Report a problem" and the answer eliminator; selected text gets a popover with
three highlight colours, underline, delete and a note. The behaviour comes from
the frame bridge (``exam_render._BRIDGE``) through ``data-*`` attributes; the
player keeps the state per attempt. The Desmos calculator is not embedded here:
the player shows its own panel next to the frame (``show_desmos`` or the
calculator).
"""

from typing import Any, Final

from app.modules.lms.domain.exam_templates import (
    ExamDevice,
    ExamTemplate,
    ExamTemplateKind,
    parse_params_schema,
)

# Interface words of the built-in templates in the three languages; ``lang`` of
# the context picks one.
_LABELS: Final = """{% set t = {
 "en": {"one": "Choose one answer", "all": "Choose all that apply",
        "answer": "Answer", "passage": "Passage", "question": "Question",
        "mark": "Mark for Review", "mark_short": "Mark", "report": "Report a problem",
        "strike": "Cross out answer choices", "eliminate": "Cross out choice",
        "undo": "Undo", "resize": "Drag to resize the passage and the question",
        "tools": "Text tools", "yellow": "Yellow highlight",
        "blue": "Blue highlight", "pink": "Pink highlight",
        "underline": "Underline", "delete": "Delete highlight",
        "note": "Add a note", "save": "Save", "cancel": "Cancel"},
 "ru": {"one": "Выберите один ответ", "all": "Выберите все подходящие ответы",
        "answer": "Ответ", "passage": "Текст", "question": "Вопрос",
        "mark": "Отметить для проверки", "mark_short": "Отметить",
        "report": "Сообщить о проблеме",
        "strike": "Зачёркивать варианты ответа", "eliminate": "Зачеркнуть вариант",
        "undo": "Вернуть",
        "resize": "Перетащите, чтобы изменить ширину текста и вопроса",
        "tools": "Работа с текстом", "yellow": "Жёлтое выделение",
        "blue": "Синее выделение", "pink": "Розовое выделение",
        "underline": "Подчеркнуть", "delete": "Удалить выделение",
        "note": "Добавить заметку", "save": "Сохранить", "cancel": "Отмена"},
 "uz": {"one": "Bitta javobni tanlang", "all": "Barcha mos javoblarni tanlang",
        "answer": "Javob", "passage": "Matn", "question": "Savol",
        "mark": "Tekshirish uchun belgilash", "mark_short": "Belgilash",
        "report": "Muammo haqida xabar berish",
        "strike": "Javob variantlarini chizib tashlash",
        "eliminate": "Variantni chizib tashlash",
        "undo": "Qaytarish",
        "resize": "Matn va savol kengligini oʻzgartirish uchun suring",
        "tools": "Matn bilan ishlash", "yellow": "Sariq belgi",
        "blue": "Koʻk belgi", "pink": "Pushti belgi",
        "underline": "Tagiga chizish", "delete": "Belgini oʻchirish",
        "note": "Izoh qoʻshish", "save": "Saqlash", "cancel": "Bekor qilish"},
}[lang] %}"""

_STYLE: Final = """
<style>
:root{--accent:{{ {'blue':'#2453d4','teal':'#0f766e',
'purple':'#6d28d9'}[params.accent] }};
--ink:#1e1f24;--ink-2:#45474f;--muted:#6b6e78;--line:#c9ccd4;--line-2:#9a9ea8;
--bg:#fff;--bg-2:#eef0f4;
--serif:"Noto Serif","Source Serif Pro",Georgia,"Times New Roman",serif;
--sans:Inter,Roboto,system-ui,-apple-system,"Segoe UI",sans-serif}
*{box-sizing:border-box}
[hidden]{display:none!important}
html,body{margin:0;height:100%;background:var(--bg);color:var(--ink);
font:1rem/1.6 var(--sans)}
button{font:inherit;color:inherit;cursor:pointer}
.read{font-family:var(--serif);font-size:1.0625rem;line-height:1.7}
.read img{max-width:100%;height:auto}
.prompt{margin:0 0 18px}
.qbar{container-type:inline-size;display:flex;align-items:center;gap:12px;
background:var(--bg-2);padding-right:8px}
.num{flex:none;display:inline-flex;align-items:center;justify-content:center;min-width:36px;
height:36px;padding:0 8px;background:var(--ink);color:#fff;font-weight:700}
.mark,.report{flex:none;display:inline-flex;align-items:center;gap:6px;min-height:36px;
padding:0;border:0;background:none;font-size:.875rem;font-weight:500;white-space:nowrap}
.mark svg{width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:1.8}
.mark[aria-pressed=true] svg{fill:#c62828;stroke:#c62828}
.qmeta{flex:1 1 0;margin-left:auto;text-align:right;font-size:.75rem;color:var(--muted);
white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}
.report{font-size:.75rem;font-weight:600;color:var(--muted)}
.report:hover{color:#c62828}
.report svg{width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:2}
.short{display:none}
@container (max-width:560px){.mark .long{display:none}.mark .short{display:inline}
.report .lbl{display:none}.report{min-width:36px;justify-content:center}}
.abc{min-width:38px;height:28px;padding:0 6px;border:1.5px solid var(--ink-2);
border-radius:4px;background:var(--bg);font-size:.75rem;font-weight:700;
text-decoration:line-through}
.abc[aria-pressed=true]{background:var(--ink);border-color:var(--ink);color:#fff}
.rule{height:3px;margin-bottom:20px;background:repeating-linear-gradient(90deg,
var(--ink) 0 12px,transparent 12px 18px)}
.choices{list-style:none;margin:0;padding:0;display:grid;gap:12px}
.row{display:flex;align-items:center;gap:8px}
.choice{position:relative;flex:1;display:flex;align-items:flex-start;gap:12px;
min-height:50px;padding:11px 16px;border:1.5px solid var(--line-2);border-radius:10px;
background:var(--bg);cursor:pointer;font-family:var(--serif);font-size:1.0625rem;
transition:border-color .15s,box-shadow .15s}
.choice:hover{border-color:var(--ink-2)}
.choice:has(input:checked){border-color:var(--accent);
box-shadow:0 0 0 2px var(--accent)}
.choice input{position:absolute;opacity:0;width:1px;height:1px}
.choice input:focus-visible~.letter{outline:3px solid var(--accent);outline-offset:2px}
.letter{flex:none;display:inline-flex;align-items:center;justify-content:center;
width:28px;height:28px;margin-top:1px;border:1.5px solid var(--ink-2);border-radius:50%;
font:700 .875rem/1 var(--sans)}
.choice:has(input:checked) .letter{background:var(--accent);border-color:var(--accent);
color:#fff}
.strike,.undo{display:none;flex:none}
.strike{position:relative;align-items:center;justify-content:center;width:28px;
height:28px;padding:0;border:1.5px solid var(--ink-2);border-radius:50%;
background:var(--bg);font-size:.8125rem;font-weight:700}
.strike::after{content:"";position:absolute;left:-4px;right:-4px;top:50%;
border-top:1.5px solid var(--ink)}
body[data-eliminating] .row:not([data-struck]) .strike{display:inline-flex}
.undo{min-width:44px;padding:4px;border:0;background:none;font-size:.875rem;
font-weight:600;text-decoration:underline}
.row[data-struck] .undo{display:inline-block}
.row[data-struck] .choice{color:var(--muted);border-color:var(--line)}
.row{position:relative}
.row[data-struck] .choice{padding-right:96px}
.row[data-struck] .choice::after{content:"";position:absolute;left:12px;right:12px;
top:50%;border-top:2px solid var(--ink-2)}
.row[data-struck] .undo{position:absolute;right:10px;top:50%;transform:translateY(-50%);
z-index:1;background:var(--bg)}
.row[data-struck] .letter{border-color:var(--line-2)}
.field{width:100%;min-height:48px;padding:10px 12px;font:inherit;
border:1.5px solid var(--line-2);border-radius:10px}
textarea.field{min-height:160px;resize:vertical}
.field:focus{outline:3px solid var(--accent);outline-offset:1px}
.math-display{display:block;text-align:center;margin:8px 0}
::highlight(ihsp-hl-yellow){background-color:#f9e39a}
::highlight(ihsp-hl-blue){background-color:#bfdff6}
::highlight(ihsp-hl-pink){background-color:#f7c6da}
::highlight(ihsp-hl-underline){text-decoration:underline 2px;text-underline-offset:3px}
::highlight(ihsp-hl-note){text-decoration:underline dotted 2px #b45309}
.pop{position:fixed;z-index:10;display:flex;flex-wrap:wrap;align-items:center;gap:6px;
max-width:calc(100vw - 8px);padding:6px 8px;border-radius:10px;background:var(--bg);
box-shadow:0 6px 24px rgb(0 0 0/.2),0 0 0 1px rgb(0 0 0/.06)}
.pop button{display:inline-flex;align-items:center;justify-content:center;
min-width:32px;
height:32px;padding:0 6px;border:0;border-radius:6px;background:none}
.pop button:hover{background:var(--bg-2)}
.pop button:disabled{opacity:.35;cursor:default}
.pop .sw{min-width:24px;width:24px;height:24px;padding:0;border-radius:50%;
border:1.5px solid rgb(0 0 0/.15)}
.pop .y{background:#f9e39a}.pop .b{background:#bfdff6}.pop .p{background:#f7c6da}
.pop .sep{width:1px;height:20px;background:var(--line)}
.pop svg{width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:1.8}
.noteform{flex-basis:100%;display:grid;gap:6px;padding:4px 2px 2px}
.noteform textarea{width:min(280px,80vw);min-height:72px;padding:8px;font:inherit;
font-size:.875rem;border:1.5px solid var(--line-2);border-radius:8px}
.noteform div{display:flex;justify-content:flex-end;gap:6px}
.pop .dark{padding:0 14px;background:var(--ink);color:#fff}
.pop .dark:hover{background:var(--ink-2)}
</style>
"""

_ICON_MARK: Final = (
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 3.5h10v17l-5-3.6-5 3.6z"/>'
    "</svg>"
)
_ICON_FLAG: Final = (
    '<svg viewBox="0 0 24 24" aria-hidden="true">'
    '<path d="M5 21V4M5 4h12l-2.5 4L17 12H5"/>'
    "</svg>"
)

_QUESTION_BAR: Final = (
    """
<div class="qbar"><span class="num">{{ question.index }}</span>
<button type="button" class="mark" data-mark aria-pressed="false">"""
    + _ICON_MARK
    + """<span class="long">{{ t.mark }}</span>"""
    + """<span class="short">{{ t.mark_short }}</span>
</button>
<span class="qmeta" title="{{ section.title }}"""
    + """{% if module.title %} · {{ module.title }}{% endif %}">
{{ section.title }}{% if module.title %} · {{ module.title }}{% endif %}
</span>
<button type="button" class="report" data-report aria-label="{{ t.report }}"
 title="{{ t.report }}">"""
    + _ICON_FLAG
    + """<span class="lbl">{{ t.report }}</span></button>
{% if question.type in ["single", "multiple"] %}
<button type="button" class="abc" data-strike-mode aria-pressed="false"
 aria-label="{{ t.strike }}" title="{{ t.strike }}">ABC</button>
{% endif %}
</div><div class="rule" aria-hidden="true"></div>
"""
)

_ANSWER: Final = """
{% set letters = "ABCDEFGHIJ" %}
{% if question.type in ["single", "multiple"] %}
<fieldset style="border:0;margin:0;padding:0">
<legend style="position:absolute;left:-9999px">
{{ t.one if question.type == "single" else t.all }}
</legend>
<ul class="choices">
{% for choice in question.choices %}
{% set letter = letters[loop.index0] if loop.index0 < 10 else loop.index %}
<li class="row" data-choice="{{ choice.id }}"><label class="choice">
<input data-answer name="q-{{ question.id }}"
 type="{{ 'radio' if question.type == 'single' else 'checkbox' }}"
 value="{{ choice.id }}">
{% if params.answer_style == "letters" %}<span class="letter" aria-hidden="true">
{{ letter }}</span>{% endif %}
<span class="text">{{ choice.text_html }}</span>
</label>
<button type="button" class="strike" data-strike="{{ choice.id }}" aria-pressed="false"
 aria-label="{{ t.eliminate }} {{ letter }}">
<span aria-hidden="true">{{ letter }}</span>
</button>
<button type="button" class="undo" data-undo="{{ choice.id }}">{{ t.undo }}</button>
</li>
{% endfor %}
</ul>
</fieldset>
{% elif question.type == "free" %}
<textarea class="field" data-answer aria-label="{{ t.answer }}"></textarea>
{% else %}
<input class="field" data-answer aria-label="{{ t.answer }}"
 {% if question.type == "number" %}inputmode="decimal"{% endif %} autocomplete="off">
{% endif %}
"""

_POPOVER: Final = """
<div class="pop" data-ann-pop hidden role="toolbar" aria-label="{{ t.tools }}">
<button type="button" class="sw y" data-ann-color="yellow" aria-label="{{ t.yellow }}"
 title="{{ t.yellow }}"></button>
<button type="button" class="sw b" data-ann-color="blue" aria-label="{{ t.blue }}"
 title="{{ t.blue }}"></button>
<button type="button" class="sw p" data-ann-color="pink" aria-label="{{ t.pink }}"
 title="{{ t.pink }}"></button>
<span class="sep" aria-hidden="true"></span>
<button type="button" data-ann-underline aria-label="{{ t.underline }}"
 title="{{ t.underline }}"><u style="font-weight:700">U</u></button>
<button type="button" data-ann-delete aria-label="{{ t.delete }}"
 title="{{ t.delete }}"><svg viewBox="0 0 24 24" aria-hidden="true">
<path d="M4 7h16M9.5 7V4.5h5V7M6.5 7l1 13h9l1-13"/>
</svg></button>
<button type="button" data-ann-note aria-label="{{ t.note }}" title="{{ t.note }}">
<svg viewBox="0 0 24 24" aria-hidden="true">
<path d="M5 4h14v11l-5 5H5zM14 20v-5h5M8 9h8M8 12.5h5"/>
</svg></button>
<div class="noteform" data-ann-note-form hidden>
<textarea data-ann-note-text maxlength="1000" aria-label="{{ t.note }}"></textarea>
<div><button type="button" data-ann-cancel>{{ t.cancel }}</button>
<button type="button" class="dark" data-ann-note-save>{{ t.save }}</button></div>
</div>
</div>
"""

_HEAD: Final = (
    _LABELS + "<!doctype html><html lang='{{ lang }}'><head><meta charset='utf-8'>"
    "<meta name='viewport' content='width=device-width,initial-scale=1'>"
    "<title>{{ exam.title }}</title>" + _STYLE
)

_DESKTOP: Final = (
    _HEAD
    + """
<style>
.split{display:grid;height:100%;padding:0 32px;
grid-template-columns:{{ 'minmax(0,var(--pl,1fr)) 18px minmax(0,var(--pr,1fr))'
 if question.passage_html else 'minmax(0,1fr)' }}}
.pane{min-width:0;overflow-y:auto;overscroll-behavior:contain;padding:24px 0}
.pane.passage{padding-right:24px}
.pane.question{padding-left:{{ '24px' if question.passage_html else '0' }}}
.solo{width:100%;max-width:760px;margin:0 auto}
.divider{position:relative;display:flex;justify-content:center;cursor:col-resize;
touch-action:none}
.divider::before{content:"";width:3px;height:100%;background:var(--ink-2)}
.divider .grip{position:absolute;top:50%;left:1px;display:flex;align-items:center;
justify-content:center;width:16px;height:36px;margin-top:-18px;border-radius:5px;
background:var(--ink-2);color:#fff;font-size:10px;letter-spacing:-1px}
.divider:hover::before,.divider:hover .grip,.divider:focus-visible .grip{
background:var(--accent)}
.divider:focus-visible{outline:none}
</style></head><body>
<main class="split" data-split>
{% if question.passage_html %}
<section class="pane passage" aria-label="{{ t.passage }}">
<div class="read" data-ann-target="passage">{{ question.passage_html }}</div></section>
<div class="divider" role="separator" aria-orientation="vertical"
 aria-label="{{ t.resize }}" aria-valuemin="25" aria-valuemax="75" aria-valuenow="50"
 tabindex="0" data-split-handle>
<span class="grip" aria-hidden="true">&#8249;&#8250;</span>
</div>
{% endif %}
<section class="pane question" aria-label="{{ t.question }}">
<div{% if not question.passage_html %} class="solo"{% endif %}>
"""
    + _QUESTION_BAR
    + """<div class="prompt read" data-ann-target="prompt">
{{ question.text_html }}</div>
"""
    + _ANSWER
    + "</div></section></main>"
    + _POPOVER
    + "</body></html>"
)

_MOBILE: Final = (
    _HEAD
    + """
<style>
main{padding:12px 14px 24px}
.qmeta{display:none}
.report{font-size:.6875rem}
.passage-box{margin:0 0 16px;border:1.5px solid var(--line);border-radius:10px}
.passage-box summary{min-height:44px;display:flex;align-items:center;padding:0 14px;
font-weight:600;cursor:pointer}
.passage-box .read{padding:0 14px 14px}
.qbar{margin:0 -14px;padding-right:12px}
.rule{margin:0 -14px 16px}
</style></head><body>
<main>
{% if question.passage_html %}
<details class="passage-box" open><summary>{{ t.passage }}</summary>
<div class="read" data-ann-target="passage">{{ question.passage_html }}</div>
</details>
{% endif %}
<section aria-label="{{ t.question }}">
"""
    + _QUESTION_BAR
    + """<div class="prompt read" data-ann-target="prompt">
{{ question.text_html }}</div>
"""
    + _ANSWER
    + "</section></main>"
    + _POPOVER
    + "</body></html>"
)


def _params(show_desmos: bool) -> list[dict[str, Any]]:
    return [
        {
            "name": "show_desmos",
            "type": "bool",
            "default": show_desmos,
            "label": {
                "en": "Show the Desmos calculator",
                "ru": "Показывать калькулятор Desmos",
                "uz": "Desmos kalkulyatorini koʻrsatish",
            },
        },
        {
            "name": "answer_style",
            "type": "enum",
            "default": "letters",
            "options": ["letters", "plain"],
            "label": {
                "en": "Answer choices",
                "ru": "Варианты ответа",
                "uz": "Javob variantlari",
            },
        },
        {
            "name": "accent",
            "type": "enum",
            "default": "blue",
            "options": ["blue", "teal", "purple"],
            "label": {"en": "Accent colour", "ru": "Цвет акцента", "uz": "Urgʻu rangi"},
        },
    ]


_SOURCES: Final[dict[ExamDevice, str]] = {"desktop": _DESKTOP, "mobile": _MOBILE}
_DESMOS_DEFAULT: Final[dict[ExamTemplateKind, bool]] = {"sat": True, "ap": False}


def builtin_template(kind: ExamTemplateKind, device: ExamDevice) -> ExamTemplate | None:
    """Return the built-in template of SAT or AP for the device (custom has none)."""
    if kind not in _DESMOS_DEFAULT:
        return None
    return ExamTemplate(
        kind=kind,
        variant=device,
        source=_SOURCES[device],
        params_schema=parse_params_schema(_params(_DESMOS_DEFAULT[kind])),
        builtin=True,
    )
