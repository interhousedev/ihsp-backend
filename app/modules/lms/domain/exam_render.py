"""Rendering exam questions through an administrator's Jinja template.

The template runs in an immutable sandbox with autoescaping and strict undefined
names, without a loader (no ``include``/``extends``/``import``), without
extensions and with a short list of filters. Its context holds only what the
student sees: the question as ``render_questions`` returns it (no correct
answers, no explanations), the sanitized HTML of the prompt and the options, the
template's parameters and the device. The output is capped; any failure while
rendering is a ``ExamRenderError`` and the player falls back to its own view.
"""

import functools
import json
from collections.abc import Mapping
from typing import Any, Final

from app.modules.lms.domain.exam_templates import (
    MAX_SOURCE_BYTES,
    ExamDevice,
    ExamTemplateInvalidError,
    ParamValue,
)
from app.shared.rich_text import markdown_to_html, sanitize_html

from jinja2 import StrictUndefined, TemplateSyntaxError, nodes
from jinja2.environment import Template
from jinja2.filters import FILTERS
from jinja2.sandbox import ImmutableSandboxedEnvironment
from markupsafe import Markup

MAX_OUTPUT_CHARS: Final = 1_000_000
LANGS: Final = frozenset({"uz", "ru", "en"})
_ALLOWED_FILTERS: Final = (
    "abs capitalize center default d e escape first float int join last "
    "length count list lower max min replace reverse round sort string striptags "
    "sum title trim truncate unique upper urlencode wordcount"
).split()
_FORBIDDEN_NODES: Final = (nodes.Include, nodes.Extends, nodes.Import, nodes.FromImport)


class ExamRenderError(Exception):
    """The template failed on this question; show the built-in view instead."""


def _environment() -> ImmutableSandboxedEnvironment:
    env = ImmutableSandboxedEnvironment(
        autoescape=True, undefined=StrictUndefined, loader=None, extensions=()
    )
    env.filters = {name: FILTERS[name] for name in _ALLOWED_FILTERS}
    env.globals = {"range": env.globals["range"]}
    return env


_ENV: Final = _environment()


def compile_template(source: str) -> Template:
    """Return the compiled template, checking it as it is saved.

    Raises:
        ExamTemplateInvalidError: Too large, a syntax error (with its line), or a
            tag that would load another template.
    """
    if len(source.encode()) > MAX_SOURCE_BYTES:
        raise ExamTemplateInvalidError(
            params={"reason": "too-large", "max_bytes": MAX_SOURCE_BYTES}
        )
    return _compiled(source)


@functools.lru_cache(maxsize=32)
def _compiled(source: str) -> Template:
    try:
        tree = _ENV.parse(source)
    except TemplateSyntaxError as exc:
        raise ExamTemplateInvalidError(
            params={"reason": "syntax", "line": exc.lineno, "detail": exc.message},
            support_details=f"line {exc.lineno}: {exc.message}",
        ) from exc
    for node in tree.find_all(_FORBIDDEN_NODES):
        raise ExamTemplateInvalidError(
            params={
                "reason": "syntax",
                "line": node.lineno,
                "detail": "include, extends and import are not available",
            }
        )
    return _ENV.from_string(tree)


def render_body(template: Template, context: Mapping[str, Any]) -> str:
    """Render the template, or raise ExamRenderError (error or output too large)."""
    out: list[str] = []
    size = 0
    try:
        for chunk in template.generate(dict(context)):
            size += len(chunk)
            if size > MAX_OUTPUT_CHARS:
                raise ExamRenderError("output too large")
            out.append(chunk)
    except ExamRenderError:
        raise
    except Exception as exc:  # noqa: BLE001 - any template failure falls back
        raise ExamRenderError(f"{type(exc).__name__}: {exc}"[:500]) from exc
    return "".join(out)


def _html(markdown: str) -> Markup:
    return Markup(markdown_to_html(markdown))  # noqa: S704 - sanitized allowlist


def question_context(
    *,
    kind: str,
    title: str,
    section: Mapping[str, Any],
    module: Mapping[str, Any],
    question: Mapping[str, Any],
    index: int,
    total: int,
    params: Mapping[str, ParamValue],
    device: ExamDevice,
    passage: str = "",
    lang: str = "en",
) -> dict[str, Any]:
    """Return the template context of one question.

    ``question`` is a student render (``render_questions``): it has no
    correctness data, so none can reach the template. ``passage`` is the
    question's passage HTML; it is sanitized again before it is marked safe.
    """
    return {
        "exam": {"kind": kind, "title": title},
        "section": dict(section),
        "module": dict(module),
        "question": {
            "id": question["id"],
            "index": index,
            "total": total,
            "type": question["type"],
            "text_html": _html(question.get("prompt", "")),
            "choices": [
                {"id": option["id"], "text_html": _html(option.get("text", ""))}
                for option in question.get("options") or []
            ],
            "passage_html": (
                Markup(sanitize_html(passage))  # noqa: S704 - sanitized allowlist
                if passage.strip()
                else Markup("")
            ),
        },
        "params": dict(params),
        "device": device,
        "lang": lang if lang in LANGS else "en",
    }


# The bridge between the frame and the player: answers of ``[data-answer]``
# elements go up, the saved answer comes down. A radio group answers its value,
# checkboxes the list of checked values, any other field its text.
#
# It also runs the exam tools a template opts into with data attributes; the
# player keeps their state per attempt and question (the frame's opaque origin has
# no storage), so ``ihsp-exam-tools`` goes up on every change and the ``tools``
# of ``ihsp-exam-state`` come down on load:
# ``[data-mark]`` marks for review, ``[data-strike-mode]`` turns the eliminator on,
# ``[data-choice=ID]`` rows with ``[data-strike=ID]``/``[data-undo=ID]`` cross out
# options, ``[data-report]`` asks the player for its report dialog
# (``ihsp-exam-report``), ``[data-ann-target=passage|prompt]`` regions take
# highlights, underlines and notes from the ``[data-ann-pop]`` popover, and
# ``[data-split]`` with a ``[data-split-handle]`` is a draggable two-pane split.
_BRIDGE: Final = """(function(){
var Q=__QID__,P=__ORIGIN__,D=document;
function all(s,r){return Array.prototype.slice.call((r||D).querySelectorAll(s));}
function els(){return all('[data-answer]');}
function kind(el){return (el.type||'').toLowerCase();}
function read(){var c=[],r=null,t=null,box=false;
els().forEach(function(el){var k=kind(el);
if(k==='checkbox'){box=true;if(el.checked)c.push(el.value);}
else if(k==='radio'){if(el.checked)r=el.value;}
else if('value' in el){t=el.value;}});return box?c:(r!==null?r:t);}
function post(m){parent.postMessage(m,P);}
function send(){post({type:'ihsp-exam-answer',question_id:Q,value:read()});}
var S={marked:false,eliminating:false,struck:[],highlights:[]};
function tools(){post({type:'ihsp-exam-tools',question_id:Q,marked:S.marked,
eliminating:S.eliminating,struck:S.struck.slice(),highlights:S.highlights.slice()});}
function press(s,on,r){all(s,r).forEach(function(b){
b.setAttribute('aria-pressed',on?'true':'false');});}
function flag(el,name,on){if(on)el.setAttribute(name,'');else el.removeAttribute(name);}
function paint(){press('[data-mark]',S.marked);
press('[data-strike-mode]',S.eliminating);
flag(D.body,'data-eliminating',S.eliminating);
all('[data-choice]').forEach(function(row){
var out=S.struck.indexOf(row.getAttribute('data-choice'))>=0;
flag(row,'data-struck',out);press('[data-strike]',out,row);});lights();}
function strike(id){if(!id)return;var i=S.struck.indexOf(id);
if(i>=0)S.struck.splice(i,1);else{S.struck.push(id);
els().forEach(function(el){if(el.value===id&&el.checked){el.checked=false;send();}});}
paint();tools();}
D.addEventListener('change',function(e){var el=e.target;
if(!el||!el.matches||!el.matches('[data-answer]'))return;
var i=el.checked?S.struck.indexOf(el.value):-1;
if(i>=0){S.struck.splice(i,1);paint();tools();}send();});
D.addEventListener('input',function(e){var el=e.target,k=el&&kind(el);
if(el&&el.matches&&el.matches('[data-answer]')&&k!=='radio'&&k!=='checkbox')send();});
D.addEventListener('click',function(e){
var t=e.target&&e.target.closest?e.target.closest(
'[data-mark],[data-strike-mode],[data-strike],[data-undo],[data-report]'):null;
if(!t)return;
if(t.hasAttribute('data-report')){post({type:'ihsp-exam-report',question_id:Q});return;}
if(t.hasAttribute('data-mark'))S.marked=!S.marked;
else if(t.hasAttribute('data-strike-mode'))S.eliminating=!S.eliminating;
else{e.preventDefault();
strike(t.getAttribute('data-strike')||t.getAttribute('data-undo'));
return;}
paint();tools();});
var HL=window.CSS&&CSS.highlights&&window.Highlight?CSS.highlights:null;
function root(n){return D.querySelector('[data-ann-target="'+n+'"]');}
function offset(r,node,off){var x=D.createRange();x.selectNodeContents(r);
x.setEnd(node,off);return x.toString().length;}
function span(r,a,b){var w=D.createTreeWalker(r,NodeFilter.SHOW_TEXT),x=D.createRange(),
seen=0,st=false,n;while((n=w.nextNode())){var l=n.textContent.length;
if(!st&&a<=seen+l){x.setStart(n,a-seen);st=true;}
if(st&&b<=seen+l){x.setEnd(n,b-seen);return x;}seen+=l;}return null;}
function lights(){if(!HL)return;var g={yellow:[],blue:[],pink:[],underline:[],note:[]};
S.highlights.forEach(function(h){var r=root(h.target),x=r&&span(r,h.start,h.end);
if(!x)return;if(g[h.color])g[h.color].push(x);if(h.underline)g.underline.push(x);
if(h.note)g.note.push(x);});
Object.keys(g).forEach(function(k){var h=new Highlight();
g[k].forEach(function(x){h.add(x);});HL.set('ihsp-hl-'+k,h);});}
var pop=D.querySelector('[data-ann-pop]'),sel=null,cur=-1;
function part(s){return pop?pop.querySelector(s):null;}
function hide(){if(pop)pop.hidden=true;var f=part('[data-ann-note-form]');
if(f)f.hidden=true;sel=null;cur=-1;}
function finish(){var s=window.getSelection();if(s)s.removeAllRanges();hide();}
function where(){var s=window.getSelection();if(!s||!s.rangeCount)return null;
var x=s.getRangeAt(0),list=all('[data-ann-target]');
for(var i=0;i<list.length;i++){var r=list[i];
if(r.contains(x.startContainer)&&r.contains(x.endContainer)){
var a=offset(r,x.startContainer,x.startOffset),b=offset(r,x.endContainer,x.endOffset);
return {target:r.getAttribute('data-ann-target'),start:Math.min(a,b),
end:Math.max(a,b),quote:x.toString().slice(0,200),rect:x.getBoundingClientRect()};}}
return null;}
function show(){if(!pop)return;var w=where();if(!w){hide();return;}cur=-1;
S.highlights.forEach(function(h,i){if(cur<0&&h.target===w.target&&h.start<=w.start&&
h.end>=w.end)cur=i;});
if(w.start===w.end&&cur<0){hide();return;}
sel=w;pop.hidden=false;var del=part('[data-ann-delete]');if(del)del.disabled=cur<0;
var nt=part('[data-ann-note-text]');
if(nt)nt.value=cur>=0?(S.highlights[cur].note||''):'';
place();}
function place(){if(!sel||!pop)return;var r=sel.rect,h=pop.offsetHeight,top=r.bottom+8;
if(top+h>window.innerHeight&&r.top-h-8>=4)top=r.top-h-8;
else if(top+h>window.innerHeight)top=Math.max(4,window.innerHeight-h-4);
pop.style.top=top+'px';pop.style.left=Math.max(4,Math.min(
window.innerWidth-pop.offsetWidth-4,
r.left+r.width/2-pop.offsetWidth/2))+'px';}
function apply(fn){if(!sel)return;var h=cur>=0?S.highlights[cur]:null;
if(!h){if(sel.start>=sel.end)return;h={target:sel.target,start:sel.start,end:sel.end,
color:null,underline:false,note:'',quote:sel.quote};S.highlights.push(h);}
fn(h);if(!h.color&&!h.underline&&!h.note)S.highlights.splice(S.highlights.indexOf(h),1);
lights();tools();}
if(pop){pop.addEventListener('mousedown',function(e){
if(e.target.tagName!=='TEXTAREA')e.preventDefault();});
pop.addEventListener('click',function(e){var b=e.target.closest('button');if(!b)return;
if(b.hasAttribute('data-ann-color')){var c=b.getAttribute('data-ann-color');
apply(function(h){h.color=c;});finish();}
else if(b.hasAttribute('data-ann-underline')){
apply(function(h){h.underline=!h.underline;});finish();}
else if(b.hasAttribute('data-ann-delete')){if(cur>=0){S.highlights.splice(cur,1);
lights();tools();}finish();}
else if(b.hasAttribute('data-ann-note')){var f=part('[data-ann-note-form]');
if(f){f.hidden=false;place();var ta=part('[data-ann-note-text]');if(ta)ta.focus();}}
else if(b.hasAttribute('data-ann-note-save')){var t=part('[data-ann-note-text]');
var v=t?t.value.trim().slice(0,1000):'';
apply(function(h){h.note=v;if(!h.color&&!h.underline&&v)h.color='yellow';});finish();}
else if(b.hasAttribute('data-ann-cancel'))finish();});}
function later(e){if(pop&&e.target&&pop.contains(e.target))return;setTimeout(show,0);}
D.addEventListener('mouseup',later);D.addEventListener('touchend',later);
D.addEventListener('keyup',function(e){
if(e.key==='Escape'){finish();post({type:'ihsp-exam-escape',question_id:Q});return;}
later(e);});
all('[data-split-handle]').forEach(function(h){var box=h.closest('[data-split]');
if(!box)return;function set(p){p=Math.max(25,Math.min(75,p));
box.style.setProperty('--pl',p+'fr');box.style.setProperty('--pr',(100-p)+'fr');
h.setAttribute('aria-valuenow',String(Math.round(p)));}
h.addEventListener('pointerdown',function(e){e.preventDefault();
if(h.setPointerCapture)h.setPointerCapture(e.pointerId);
function mv(ev){var r=box.getBoundingClientRect();set((ev.clientX-r.left)/r.width*100);}
function up(){h.removeEventListener('pointermove',mv);
h.removeEventListener('pointerup',up);}
h.addEventListener('pointermove',mv);h.addEventListener('pointerup',up);});
h.addEventListener('keydown',function(e){
var v=Number(h.getAttribute('aria-valuenow'))||50;
if(e.key==='ArrowLeft'){set(v-5);e.preventDefault();}
if(e.key==='ArrowRight'){set(v+5);e.preventDefault();}});});
function valid(h){return !!h&&typeof h.target==='string'&&typeof h.start==='number'&&
typeof h.end==='number'&&h.end>h.start;}
window.addEventListener('message',function(e){if(e.source!==parent)return;var d=e.data;
if(!d||d.type!=='ihsp-exam-state')return;
var v=d.value;els().forEach(function(el){var k=kind(el);
if(k==='checkbox')el.checked=Array.isArray(v)&&v.indexOf(el.value)>=0;
else if(k==='radio')el.checked=v===el.value;
else if('value' in el)el.value=(v==null||typeof v==='object')?'':String(v);});
var k=d.tools;if(k&&typeof k==='object'){S.marked=!!k.marked;
S.eliminating=!!k.eliminating;
S.struck=Array.isArray(k.struck)?k.struck.filter(function(x){
return typeof x==='string';}):[];
S.highlights=Array.isArray(k.highlights)?k.highlights.filter(valid):[];}
if(typeof d.zoom==='number'&&d.zoom>=0.5&&d.zoom<=2)
D.documentElement.style.fontSize=(16*d.zoom)+'px';
paint();});
function size(){post({type:'ihsp-exam-size',question_id:Q,
height:D.documentElement.scrollHeight});}
if(window.ResizeObserver)new ResizeObserver(size).observe(D.documentElement);
paint();post({type:'ihsp-exam-ready',question_id:Q});size();
})();"""

_FALLBACK: Final = (
    "parent.postMessage({type:'ihsp-exam-fallback',question_id:__QID__},__ORIGIN__);"
)


def _script(code: str, question_id: str, parent_origin: str) -> str:
    # json.dumps escapes quotes; "</" is split so the data cannot end the script.
    def literal(value: str) -> str:
        return json.dumps(value).replace("</", "<\\/")

    return code.replace("__QID__", literal(question_id)).replace(
        "__ORIGIN__", literal(parent_origin)
    )


# KaTeX for the ``math-inline``/``math-display`` holders of ``markdown_to_html``:
# the LMS serves its own copy under /katex/ (apps/lms/scripts/copy-katex.mjs in
# iht-web, CORS for the opaque frame) and the options are the player's
# MATH_OPTIONS (packages/ui use-katex.ts) without throwing: bad TeX stays as text.
KATEX_PATH: Final = "/katex"
_MATH: Final = """(function(){var K=window.katex;if(!K)return;
document.querySelectorAll('span.math-inline,span.math-display').forEach(function(el){
try{K.render(el.textContent||'',el,{throwOnError:false,trust:false,strict:'ignore',
maxSize:50,maxExpand:1000,output:'htmlAndMathml',
displayMode:el.classList.contains('math-display')});}catch(e){}});})();"""


def has_math(body: str) -> bool:
    """Return whether the rendered body holds a math span for KaTeX."""
    return "math-inline" in body or "math-display" in body


def _math_tags(assets_origin: str) -> str:
    base = Markup.escape(assets_origin.rstrip("/") + KATEX_PATH)
    return (
        f'<link rel="stylesheet" href="{base}/katex.min.css">'
        f'<script src="{base}/katex.min.js"></script>'
        f"<script>{_MATH}</script>"
    )


def _document(body: str, script: str, title: str, head: str = "") -> str:
    tag = f"{head}<script>{script}</script>"
    lowered = body.lower()
    if "<html" in lowered:
        at = lowered.rfind("</body>")
        return body[:at] + tag + body[at:] if at >= 0 else body + tag
    safe_title = Markup.escape(title)
    return (
        '<!doctype html><html><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{safe_title}</title></head><body>{body}{tag}</body></html>"
    )


def exam_document(
    body: str,
    *,
    question_id: str,
    parent_origin: str,
    title: str = "",
    assets_origin: str | None = None,
) -> str:
    """Return the frame document: the rendered body plus the answer bridge.

    A full document (``<html>``) gets the bridge before ``</body>``; a fragment is
    wrapped in a minimal page with a mobile viewport. A body with math loads the
    LMS copy of KaTeX (``assets_origin``, the parent origin by default) and
    renders it before the bridge runs.
    """
    origin = assets_origin or parent_origin
    math = _math_tags(origin) if has_math(body) else ""
    return _document(
        body, _script(_BRIDGE, question_id, parent_origin), title, head=math
    )


def fallback_document(*, question_id: str, parent_origin: str) -> str:
    """Return the document that tells the player to show its own view."""
    return _document("", _script(_FALLBACK, question_id, parent_origin), "")


def render_question(
    template: Template,
    context: Mapping[str, Any],
    *,
    parent_origin: str,
    assets_origin: str | None = None,
) -> str:
    """Render one question into its frame document (ExamRenderError on error)."""
    body = render_body(template, context)
    return exam_document(
        body,
        question_id=str(context["question"]["id"]),
        parent_origin=parent_origin,
        title=str(context["exam"]["title"]),
        assets_origin=assets_origin,
    )
