"""Guard: who may act on an Administration or superuser account."""

from app.modules.identity.domain.errors import PrivilegedTargetForbiddenError
from app.modules.identity.domain.user import User
from app.shared.actor import Actor, Role


def guard_privileged_target(actor: Actor, user: User) -> None:
    """Refuse a non-superuser acting on an admin or su account (self is fine)."""
    if actor.user_id == user.id or actor.has(Role.SU):
        return
    if user.roles & {Role.ADMIN, Role.SU}:
        raise PrivilegedTargetForbiddenError()
