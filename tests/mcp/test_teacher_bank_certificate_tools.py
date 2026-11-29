"""Teacher tools for the question bank and course certificates."""

import dataclasses
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.interfaces.mcp.constants import SCOPES_BY_SERVER
from app.modules.certificates.domain.course.rules import CertificateSettings
from app.modules.certificates.domain.course.values import (
    CertificateTemplate,
    IssuedCertificate,
)
from app.modules.notebooks.domain.question_bank import BankQuestion
from app.shared.base_error import ForbiddenError
from app.shared.ids import new_id
from tests.mcp.conftest import World
from tests.mcp.helpers import call, data_of, registered_tools

import pytest

SCOPES = SCOPES_BY_SERVER["teacher"]
EMIS = 4242
NOW = datetime(2026, 11, 2, 9, tzinfo=UTC)

BANK_TOOLS = {
    "list_bank_topics",
    "list_curriculum_topics",
    "list_bank_questions",
    "draw_bank_questions",
    "create_bank_questions",
    "update_bank_question",
    "set_bank_question_visibility",
    "delete_bank_question",
}
CERT_TOOLS = {
    "get_course_certificate_settings",
    "update_course_certificate_settings",
    "list_certificate_templates",
    "create_certificate_template",
    "update_certificate_template",
    "list_course_certificates",
    "issue_course_certificates",
    "revoke_course_certificate",
}


def _row(qid: UUID | None = None) -> BankQuestion:
    return BankQuestion(
        id=qid or new_id(),
        emis_subject_id=EMIS,
        topic="Fractions",
        question="1/2 + 1/2?",
        answer="1",
        options=("1", "2"),
        explanation=None,
        difficulty="easy",
        origin="teacher",
        visibility="teacher",
        owner_id=new_id(),
        created_at=NOW,
    )


class Saved:
    def __init__(self, saved: int, skipped: int) -> None:
        self.saved = [None] * saved
        self.skipped = [None] * skipped


class FakeBank:
    """QuestionBankService slice; `deny` makes every call refuse the caller."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []
        self.deny = False

    def _log(self, name: str, args: tuple[Any, ...], kw: dict[str, Any]) -> None:
        if self.deny:
            raise ForbiddenError()
        self.calls.append((name, args, kw))

    async def topics(self, *a: Any) -> dict[str, int]:
        self._log("topics", a, {})
        return {"Fractions": 3}

    async def curriculum_topics(self, *a: Any) -> list[str]:
        self._log("curriculum_topics", a, {})
        return ["Fractions", "Decimals"]

    async def list_questions(self, *a: Any, **kw: Any) -> tuple[list[Any], int]:
        self._log("list_questions", a, kw)
        return [_row()], 1

    async def draw(self, *a: Any, **kw: Any) -> list[BankQuestion]:
        self._log("draw", a, kw)
        return [_row(), _row()]

    async def save_generated(self, *a: Any, **kw: Any) -> Saved:
        self._log("save_generated", a, kw)
        return Saved(len(kw["questions"]), 0)

    async def edit(self, *a: Any, **kw: Any) -> BankQuestion:
        self._log("edit", a, kw)
        return _row(a[1])

    async def set_visibility(self, *a: Any) -> None:
        self._log("set_visibility", a, {})

    async def delete(self, *a: Any) -> None:
        self._log("delete", a, {})


def _issued(course_id: UUID, revoked: bool = False) -> IssuedCertificate:
    return IssuedCertificate(
        id=new_id(),
        code="ABCD-1234",
        course_id=course_id,
        user_id=new_id(),
        tier_key="pass",
        tier_label={"en": "Pass", "ru": "Зачёт", "uz": "Oʼtdi"},
        holder_name="Ali Valiyev",
        course_title="Algebra",
        partner=None,
        template=None,
        score_pct=80,
        issued_at=NOW,
        revoked_at=NOW if revoked else None,
        revoke_reason="Plagiarism" if revoked else None,
    )


class FakeCertificates:
    """CourseCertificates slice; only `manager` passes require_manager."""

    def __init__(self) -> None:
        self.manager: UUID | None = None
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def _check(self, name: str, user_id: UUID, *rest: Any) -> None:
        if user_id != self.manager:
            raise ForbiddenError()
        self.calls.append((name, (user_id, *rest)))

    async def get_settings(self, user_id: UUID, course_id: UUID) -> Any:
        self._check("get_settings", user_id, course_id)
        return CertificateSettings(course_id=course_id)

    async def put_settings(self, user_id: UUID, course_id: UUID, raw: Any) -> Any:
        self._check("put_settings", user_id, course_id, raw)
        return CertificateSettings(course_id=course_id)

    async def list_templates(self, user_id: UUID, course_id: UUID) -> list[Any]:
        self._check("list_templates", user_id, course_id)
        return []

    async def create_template(self, user_id: UUID, course_id: UUID, name: str) -> Any:
        self._check("create_template", user_id, course_id, name)
        return _template(course_id, name)

    async def update_template(
        self, user_id: UUID, course_id: UUID, template_id: UUID, raw: Any
    ) -> Any:
        self._check("update_template", user_id, course_id, template_id, raw)
        return _template(course_id, raw["name"], template_id)

    async def list_issued(self, user_id: UUID, course_id: UUID) -> list[Any]:
        self._check("list_issued", user_id, course_id)
        return [_issued(course_id)]

    async def issue_eligible(self, user_id: UUID, course_id: UUID) -> int:
        self._check("issue_eligible", user_id, course_id)
        return 2

    async def revoke(
        self, user_id: UUID, course_id: UUID, cert_id: UUID, reason: str
    ) -> Any:
        self._check("revoke", user_id, course_id, cert_id, reason)
        return _issued(course_id, revoked=True)


def _template(
    course_id: UUID, name: str, tid: UUID | None = None
) -> CertificateTemplate:
    return CertificateTemplate(
        id=tid or new_id(),
        course_id=course_id,
        name=name,
        background_file_id=None,
        width_px=1754,
        height_px=1240,
        fields=[{"key": "name", "x": 0.1, "y": 0.4, "w": 0.8, "h": 0.1}],
        qr={},
    )


@pytest.fixture
def bank(world: World, monkeypatch: pytest.MonkeyPatch) -> FakeBank:
    fake = FakeBank()
    _inject(world, monkeypatch, question_bank=fake)

    async def emis(subject_id: UUID) -> int:
        return EMIS

    monkeypatch.setattr(world.schedule, "subject_emis_id", emis, raising=False)
    return fake


@pytest.fixture
def certs(world: World, monkeypatch: pytest.MonkeyPatch) -> FakeCertificates:
    fake = FakeCertificates()
    _inject(world, monkeypatch, course_certificates=fake)
    return fake


def _inject(world: World, monkeypatch: pytest.MonkeyPatch, **extra: Any) -> None:
    built = world.deps

    def deps(**kw: Any) -> Any:
        return dataclasses.replace(built(**kw), **extra)

    monkeypatch.setattr(world, "deps", deps)


async def test_tools_are_registered_with_their_flags(
    world: World, bank: FakeBank, certs: FakeCertificates
) -> None:
    """Both families are on the teacher server; delete and revoke are destructive."""
    tools = {t.name: t for t in await registered_tools(world.deps(), "teacher")}

    assert BANK_TOOLS | CERT_TOOLS <= set(tools)
    for name in ("delete_bank_question", "revoke_course_certificate"):
        hints = tools[name].annotations
        assert hints is not None and hints.destructiveHint is True


async def test_tools_are_absent_without_the_services(world: World) -> None:
    """No service wired: the tools are not offered."""
    names = {t.name for t in await registered_tools(world.deps(), "teacher")}

    assert not (BANK_TOOLS | CERT_TOOLS) & names


async def test_bank_reads_resolve_the_emis_subject(
    world: World, bank: FakeBank
) -> None:
    """Topics, curriculum, pages and draws reach the service with the EMIS id."""
    subject_id = new_id()
    token, actor = world.connector_token("teacher", *SCOPES)

    async with world.session("teacher", token) as session:
        topics = await call(session, "list_bank_topics", subject_id=str(subject_id))
        plan = await call(session, "list_curriculum_topics", subject_id=str(subject_id))
        page = await call(
            session,
            "list_bank_questions",
            subject_id=str(subject_id),
            topic="Fractions",
            limit=5,
        )
        drawn = await call(
            session,
            "draw_bank_questions",
            subject_id=str(subject_id),
            topic="Fractions",
            count=2,
            seed=7,
        )

    assert data_of(topics)["items"] == [{"topic": "Fractions", "count": 3}]
    assert [i["topic"] for i in data_of(plan)["items"]] == ["Fractions", "Decimals"]
    assert data_of(page)["total"] == 1
    assert len(data_of(drawn)["items"]) == 2
    names = [name for name, _, _ in bank.calls]
    assert names == ["topics", "curriculum_topics", "list_questions", "draw"]
    assert bank.calls[0][1] == (bank.calls[0][1][0], EMIS)
    assert bank.calls[0][1][0].user_id == actor.user_id
    assert bank.calls[2][2] == {
        "emis_subject_id": EMIS,
        "topic": "Fractions",
        "limit": 5,
        "offset": 0,
    }
    assert bank.calls[3][2]["seed"] == 7


async def test_bank_writes_pass_through(world: World, bank: FakeBank) -> None:
    """Create, edit, share and delete call the matching use case."""
    qid = new_id()
    token, _ = world.connector_token("teacher", *SCOPES)

    async with world.session("teacher", token) as session:
        created = await call(
            session,
            "create_bank_questions",
            subject_id=str(new_id()),
            topic="Fractions",
            questions=[{"question": "2+2?", "answer": "4", "options": ["4", "5"]}],
            visibility="subject",
        )
        edited = await call(
            session,
            "update_bank_question",
            question_id=str(qid),
            question="3+3?",
            answer="6",
        )
        shared = await call(
            session,
            "set_bank_question_visibility",
            question_id=str(qid),
            visibility="subject",
        )
        deleted = await call(session, "delete_bank_question", question_id=str(qid))

    assert data_of(created) == {"saved": 1, "skipped": 0}
    assert data_of(edited)["id"] == str(qid)
    assert data_of(shared)["visibility"] == "subject"
    assert data_of(deleted)["deleted"] is True
    save = bank.calls[0][2]
    assert save["origin"] == "teacher" and save["visibility"] == "subject"
    assert save["questions"][0].options == ("4", "5")
    assert [n for n, _, _ in bank.calls] == [
        "save_generated",
        "edit",
        "set_visibility",
        "delete",
    ]


async def test_bank_writes_need_the_write_scope(world: World, bank: FakeBank) -> None:
    """A read-only token cannot create or delete questions."""
    scopes = [s for s in SCOPES if s != "question-bank:write"]
    token, _ = world.connector_token("teacher", *scopes)

    async with world.session("teacher", token) as session:
        created = await call(
            session,
            "create_bank_questions",
            subject_id=str(new_id()),
            topic="T",
            questions=[{"question": "q", "answer": "a"}],
        )
        deleted = await call(session, "delete_bank_question", question_id=str(new_id()))

    assert created.isError and deleted.isError
    assert bank.calls == []


async def test_bank_refusal_of_the_service_is_an_error(
    world: World, bank: FakeBank
) -> None:
    """Editing a question someone else owns is refused as on the web."""
    bank.deny = True
    token, _ = world.connector_token("teacher", *SCOPES)

    async with world.session("teacher", token) as session:
        result = await call(
            session,
            "update_bank_question",
            question_id=str(new_id()),
            question="q",
            answer="a",
        )

    assert result.isError


async def test_certificate_tools_for_a_course_writer(
    world: World, certs: FakeCertificates
) -> None:
    """Settings, templates, issued list, issue and revoke reach the service."""
    course_id, cert_id, template_id = new_id(), new_id(), new_id()
    token, actor = world.connector_token("teacher", *SCOPES)
    certs.manager = actor.user_id
    settings = {
        "enabled": True,
        "passing_pct": 70,
        "tiers": [
            {"key": "pass", "label": {"en": "Pass", "ru": "Зачёт", "uz": "Oʼtdi"}}
        ],
    }

    async with world.session("teacher", token) as session:
        got = await call(
            session, "get_course_certificate_settings", course_id=str(course_id)
        )
        put = await call(
            session,
            "update_course_certificate_settings",
            course_id=str(course_id),
            settings=settings,
        )
        made = await call(
            session,
            "create_certificate_template",
            course_id=str(course_id),
            name="Main",
        )
        laid = await call(
            session,
            "update_certificate_template",
            course_id=str(course_id),
            template_id=str(template_id),
            name="Main",
            fields=[{"key": "name", "x": 0.1, "y": 0.4, "w": 0.8, "h": 0.1}],
            qr={"style": "dots"},
        )
        listed = await call(
            session, "list_course_certificates", course_id=str(course_id)
        )
        issued = await call(
            session, "issue_course_certificates", course_id=str(course_id)
        )
        revoked = await call(
            session,
            "revoke_course_certificate",
            course_id=str(course_id),
            certificate_id=str(cert_id),
            reason="Plagiarism",
        )

    for result in (got, put, made, laid, listed, issued, revoked):
        assert not result.isError, result
    assert "tiers" in data_of(got)
    assert data_of(issued) == {"issued": 2}
    assert data_of(revoked)["revoked"] is True
    assert data_of(listed)["items"][0]["student"]["name"] == "Ali Valiyev"
    raw = dict(certs.calls)["put_settings"][2]
    assert raw["passing_pct"] == 70 and raw["tiers"][0]["key"] == "pass"
    layout = dict(certs.calls)["update_template"][3]
    assert layout["qr"]["style"] == "dots"
    assert layout["fields"][0]["key"] == "name"
    assert dict(certs.calls)["revoke"][2:] == (cert_id, "Plagiarism")


async def test_certificates_refused_to_a_non_writer(
    world: World, certs: FakeCertificates
) -> None:
    """A teacher who cannot edit the course is refused, as on the web."""
    certs.manager = new_id()
    token, _ = world.connector_token("teacher", *SCOPES)

    async with world.session("teacher", token) as session:
        read = await call(session, "list_course_certificates", course_id=str(new_id()))
        issue = await call(
            session, "issue_course_certificates", course_id=str(new_id())
        )

    assert read.isError and issue.isError
    assert certs.calls == []


async def test_certificate_writes_need_the_write_scope(
    world: World, certs: FakeCertificates
) -> None:
    """A read-only token cannot revoke."""
    scopes = [s for s in SCOPES if s != "certificates:write"]
    token, actor = world.connector_token("teacher", *scopes)
    certs.manager = actor.user_id

    async with world.session("teacher", token) as session:
        result = await call(
            session,
            "revoke_course_certificate",
            course_id=str(new_id()),
            certificate_id=str(new_id()),
            reason="x",
        )

    assert result.isError
    assert certs.calls == []


async def test_certificates_respect_the_connector_courses(
    world: World, certs: FakeCertificates
) -> None:
    """A connector limited to one course cannot touch another."""
    allowed = new_id()
    token, actor = world.connector_token("teacher", *SCOPES, f"course:{allowed}")
    certs.manager = actor.user_id

    async with world.session("teacher", token) as session:
        other = await call(session, "list_course_certificates", course_id=str(new_id()))
        mine = await call(session, "list_course_certificates", course_id=str(allowed))

    assert other.isError and not mine.isError
