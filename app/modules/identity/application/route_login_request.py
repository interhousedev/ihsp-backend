"""GET /v1/oauth/flow/login: Hydra's login URL; the page is skipped when possible."""

from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from app.modules.identity.application.flow_pages import (
    page_url,
    restart_login_url,
    used_target,
)
from app.modules.identity.application.get_login_info import GetLoginInfo
from app.modules.identity.domain.errors import ChallengeUsedError
from app.modules.identity.ports.hydra_gateway import HydraGateway

import structlog

log = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class RouteLoginRequest:
    """Decides, without rendering anything, where a login challenge goes."""

    hydra: HydraGateway
    login_info: GetLoginInfo
    id_url: str
    lms_url: str

    async def execute(self, challenge: str) -> str:
        """Return the URL to redirect to: Hydra again (SSO) or the login form."""
        form = page_url(self.id_url, "/login/", "login_challenge", challenge)
        try:
            request = await self.hydra.get_login_request(challenge)
            info = await self.login_info.describe(request)
        except ChallengeUsedError as exc:
            return used_target(exc, form)
        except Exception:  # the form shows the failure and offers a retry
            log.exception("flow_login_failed")
            return form
        if info.redirect_to:
            return info.redirect_to
        if request.skip and request.request_url:
            # Hydra has a session we refuse (other role, old second factor, blocked
            # user): restart so that the user logs in once, whoever they are.
            return restart_login_url(request.request_url)
        hints = {"client_id": info.client_id, "client_name": info.client_name}
        guest_return = self._guest_return(request.request_url)
        if guest_return:
            hints["return_to"] = guest_return
        return page_url(self.id_url, "/login/", "login_challenge", challenge, **hints)

    def _guest_return(self, request_url: str | None) -> str | None:
        """The `return_to` of the authorize request, if it is an LMS course page.

        The login page offers "Continue as a guest" with it, so only an absolute URL
        on the LMS origin (https, or http for localhost) under `/course` passes.
        """
        if not request_url:
            return None
        values = parse_qs(urlsplit(request_url).query).get("return_to")
        if not values:
            return None
        target = urlsplit(values[0])
        lms = urlsplit(self.lms_url)
        secure = target.scheme == "https" or (
            target.scheme == "http" and target.hostname in ("localhost", "127.0.0.1")
        )
        same_origin = (target.scheme, target.netloc) == (lms.scheme, lms.netloc)
        on_course = target.path == "/course" or target.path.startswith("/course/")
        return values[0] if secure and same_origin and on_course else None
