"""Course certificate tools: the staff routes of /v1/certificates/courses.

Each tool calls the CourseCertificates use case of the matching route with the
caller as the manager, so only course writers pass (as on the web). A connector
limited to some courses is refused other courses. Absent without the service.
"""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from app.interfaces.http.v1.course_certificates import (
    Labels,
    QrStyle,
    SettingsBody,
    TemplateField,
    TierBody,
)
from app.interfaces.mcp.call_log import LogSpec
from app.interfaces.mcp.constants import WRITE_LIMIT
from app.interfaces.mcp.guard import current_actor
from app.interfaces.mcp.idempotency import IdempotencyKey, once
from app.interfaces.mcp.lms.course_scope import ensure_course
from app.interfaces.mcp.toolkit import ToolKit
from app.modules.certificates.domain.course.rules import CertificateSettings
from app.modules.certificates.domain.course.values import (
    CertificateTemplate,
    IssuedCertificate,
)
from app.shared.actor import Actor

from pydantic import Field

READ = "certificates:read"
WRITE = "certificates:write"

CourseId = Annotated[UUID, Field(description="A course you can edit.")]
TemplateId = Annotated[
    UUID, Field(description="Template id (list_certificate_templates).")
]


def _settings(s: CertificateSettings) -> dict[str, Any]:
    return SettingsBody(
        enabled=s.enabled,
        passing_pct=s.passing_pct,
        optional_section_ids=list(s.optional_section_ids),
        tiers=[
            TierBody(
                key=t.key,
                label=Labels(**t.label),
                min_pct=t.min_pct,
                require_optional=t.require_optional,
                color=t.color,
            )
            for t in s.tiers
        ],
        template_id=s.template_id,
        partner_ids=list(s.partner_ids),
    ).model_dump(mode="json")


def _template(row: CertificateTemplate) -> dict[str, Any]:
    background = (
        f"/v1/certificates/templates/{row.id}/background.png?v={row.background_file_id}"
        if row.background_file_id
        else None
    )
    return {
        "id": str(row.id),
        "name": row.name,
        "background_url": background,
        "width_px": row.width_px,
        "height_px": row.height_px,
        "fields": [TemplateField(**f).model_dump(mode="json") for f in row.fields],
        "qr": QrStyle(**row.qr).model_dump(mode="json"),
    }


def _issued(r: IssuedCertificate) -> dict[str, Any]:
    issued_at: datetime = r.issued_at
    return {
        "id": str(r.id),
        "student": {"id": str(r.user_id), "name": r.holder_name},
        "tier": r.tier_key,
        "issued_at": issued_at.isoformat(),
        "code": r.code,
        "revoked": r.revoked_at is not None,
    }


def _svc(kit: ToolKit) -> Any:  # noqa: ANN401 - CourseCertificates
    return kit.deps.course_certificates


async def _caller(kit: ToolKit, course_id: UUID) -> Actor:
    actor = current_actor()
    await ensure_course(kit, actor, course_id)
    return actor


def register(kit: ToolKit) -> None:
    """Register the certificate tools when the service is wired."""
    if kit.deps.course_certificates is None:
        return
    _register_settings(kit)
    _register_templates(kit)
    _register_issued(kit)


def _register_settings(kit: ToolKit) -> None:
    @kit.tool(READ, log=LogSpec(keep=("course_id",)))
    async def get_course_certificate_settings(course_id: CourseId) -> dict[str, Any]:
        """Certificate settings of a course: on/off, passing %, tiers, template."""
        actor = await _caller(kit, course_id)
        return _settings(await _svc(kit).get_settings(actor.user_id, course_id))

    @kit.tool(
        WRITE,
        read_only=False,
        idempotent=True,
        limit=WRITE_LIMIT,
        log=LogSpec(keep=("course_id",)),
    )
    async def update_course_certificate_settings(
        course_id: CourseId, settings: SettingsBody
    ) -> dict[str, Any]:
        """Replace the certificate settings: tiers low to high, template, partners."""
        actor = await _caller(kit, course_id)
        value = await _svc(kit).put_settings(
            actor.user_id, course_id, settings.model_dump(mode="json")
        )
        return _settings(value)


def _register_templates(kit: ToolKit) -> None:
    @kit.tool(READ, log=LogSpec(keep=("course_id",)))
    async def list_certificate_templates(course_id: CourseId) -> dict[str, Any]:
        """Certificate designs of a course with their field layout and QR style."""
        actor = await _caller(kit, course_id)
        rows = await _svc(kit).list_templates(actor.user_id, course_id)
        return {"items": [_template(r) for r in rows]}

    @kit.tool(
        WRITE,
        read_only=False,
        idempotent=False,
        limit=WRITE_LIMIT,
        log=LogSpec(keep=("course_id",)),
    )
    async def create_certificate_template(
        course_id: CourseId,
        name: Annotated[str, Field(min_length=1, max_length=120)],
        idempotency_key: IdempotencyKey = None,
    ) -> dict[str, Any]:
        """Create a template with a blank page and a starting layout."""
        actor = await _caller(kit, course_id)

        async def create() -> dict[str, Any]:
            row = await _svc(kit).create_template(actor.user_id, course_id, name)
            return _template(row)

        return await once(
            kit,
            user_id=actor.user_id,
            tool="create_certificate_template",
            key=idempotency_key,
            arguments={"course_id": str(course_id), "name": name},
            create=create,
        )

    @kit.tool(
        WRITE,
        read_only=False,
        idempotent=True,
        limit=WRITE_LIMIT,
        log=LogSpec(keep=("course_id", "template_id")),
    )
    async def update_certificate_template(
        course_id: CourseId,
        template_id: TemplateId,
        name: Annotated[str, Field(min_length=1, max_length=120)],
        fields: Annotated[
            list[TemplateField],
            Field(
                max_length=24,
                description="Placed fields; positions and sizes are page fractions.",
            ),
        ],
        qr: QrStyle,
    ) -> dict[str, Any]:
        """Replace the name, field layout and QR style of a template."""
        actor = await _caller(kit, course_id)
        raw = {
            "name": name,
            "fields": [f.model_dump(mode="json") for f in fields],
            "qr": qr.model_dump(mode="json"),
        }
        row = await _svc(kit).update_template(
            actor.user_id, course_id, template_id, raw
        )
        return _template(row)


def _register_issued(kit: ToolKit) -> None:
    @kit.tool(READ, log=LogSpec(keep=("course_id",)))
    async def list_course_certificates(course_id: CourseId) -> dict[str, Any]:
        """Issued certificates of a course, revoked ones included."""
        actor = await _caller(kit, course_id)
        rows = await _svc(kit).list_issued(actor.user_id, course_id)
        return {"items": [_issued(r) for r in rows]}

    @kit.tool(
        WRITE,
        read_only=False,
        idempotent=True,
        limit=WRITE_LIMIT,
        log=LogSpec(keep=("course_id",)),
    )
    async def issue_course_certificates(course_id: CourseId) -> dict[str, Any]:
        """Issue certificates to every eligible learner now; a repeat adds none."""
        actor = await _caller(kit, course_id)
        return {"issued": await _svc(kit).issue_eligible(actor.user_id, course_id)}

    @kit.tool(
        WRITE,
        read_only=False,
        destructive=True,
        idempotent=True,
        limit=WRITE_LIMIT,
        log=LogSpec(keep=("course_id", "certificate_id")),
    )
    async def revoke_course_certificate(
        course_id: CourseId,
        certificate_id: Annotated[
            UUID, Field(description="Certificate id (list_course_certificates).")
        ],
        reason: Annotated[str, Field(min_length=1, max_length=500)],
    ) -> dict[str, Any]:
        """Revoke a certificate; its public verify page then shows it as revoked."""
        actor = await _caller(kit, course_id)
        row = await _svc(kit).revoke(actor.user_id, course_id, certificate_id, reason)
        return _issued(row)
