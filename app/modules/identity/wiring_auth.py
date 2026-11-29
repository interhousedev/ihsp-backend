"""Composition of the identity auth services (task B1)."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from app.modules.identity.application.accept_consent import AcceptConsent
from app.modules.identity.application.accept_login_for_user import LoginAcceptorImpl
from app.modules.identity.application.accept_logout import AcceptLogout
from app.modules.identity.application.account_control import AccountControlImpl
from app.modules.identity.application.account_revoker_impl import AccountRevokerImpl
from app.modules.identity.application.activate_account import ActivateAccount
from app.modules.identity.application.activation_info import ActivationInfo
from app.modules.identity.application.activation_links import ActivationLinks
from app.modules.identity.application.activation_send_email_code import (
    ActivationSendEmailCode,
)
from app.modules.identity.application.admin_reset_otp import AdminResetOtp
from app.modules.identity.application.admin_reset_password import AdminResetPassword
from app.modules.identity.application.admin_set_password import AdminSetPassword
from app.modules.identity.application.apply_otp_resets import ApplyOtpResets
from app.modules.identity.application.auto_accept_consent import AutoAcceptConsent
from app.modules.identity.application.block_user import BlockUser
from app.modules.identity.application.cancel_otp_reset import CancelOtpReset
from app.modules.identity.application.change_password import ChangePassword
from app.modules.identity.application.change_roles import ChangeRoles
from app.modules.identity.application.confirm_email_change import ConfirmEmailChange
from app.modules.identity.application.confirm_otp_enable import ConfirmOtpEnable
from app.modules.identity.application.confirm_otp_reset import ConfirmOtpReset
from app.modules.identity.application.confirm_password_reset import (
    ConfirmPasswordReset,
)
from app.modules.identity.application.connector_status import ConnectorStatus
from app.modules.identity.application.course_creators import ManageCourseCreators
from app.modules.identity.application.create_connector import CreateConnector
from app.modules.identity.application.create_invited_user import CreateInvitedUser
from app.modules.identity.application.create_staff_account import CreateStaffAccount
from app.modules.identity.application.create_teacher import CreateTeacher
from app.modules.identity.application.deactivate_teacher import DeactivateTeacher
from app.modules.identity.application.decide_scope_offer import DecideScopeOffer
from app.modules.identity.application.deletion_notice import DeletionTelegramNotice
from app.modules.identity.application.disable_otp import DisableOtp
from app.modules.identity.application.enable_otp import EnableOtp
from app.modules.identity.application.exchange_code import ExchangeCode
from app.modules.identity.application.exchange_telegram_init_data import (
    ExchangeTelegramInitData,
)
from app.modules.identity.application.factor_support import TotpVerifier
from app.modules.identity.application.get_consent_info import GetConsentInfo
from app.modules.identity.application.get_login_info import GetLoginInfo
from app.modules.identity.application.get_mcp_scopes import GetMcpScopes
from app.modules.identity.application.get_mcp_setup import GetMcpSetup, McpEndpoints
from app.modules.identity.application.get_me import GetMe
from app.modules.identity.application.get_user_detail import GetUserDetail
from app.modules.identity.application.handle_token_hook import HandleTokenHook
from app.modules.identity.application.link_telegram_account import LinkTelegramAccount
from app.modules.identity.application.list_activity import ListActivity
from app.modules.identity.application.list_audit import ListAudit
from app.modules.identity.application.list_connectors import ListConnectors
from app.modules.identity.application.list_mcp_activity import ListMcpActivity
from app.modules.identity.application.list_oauth_clients import ListOAuthClients
from app.modules.identity.application.list_scope_offers import ListScopeOffers
from app.modules.identity.application.list_sessions import ListSessions
from app.modules.identity.application.list_teachers import ListTeachers
from app.modules.identity.application.list_telegram_accounts import (
    ListTelegramAccounts,
)
from app.modules.identity.application.list_users import ListUsers
from app.modules.identity.application.log_in_with_emis_id import LogInWithEmisId
from app.modules.identity.application.log_in_with_new_password import (
    LogInWithNewPassword,
)
from app.modules.identity.application.log_in_with_otp import LogInWithOtp
from app.modules.identity.application.log_in_with_password import LogInWithPassword
from app.modules.identity.application.log_out_client import LogOutClient
from app.modules.identity.application.mcp_clients import McpClients, RegisterMcpClient
from app.modules.identity.application.offer_mcp_scopes import OfferMcpScopes
from app.modules.identity.application.otp_service import OtpService
from app.modules.identity.application.password_authenticator import (
    PasswordAuthenticator,
)
from app.modules.identity.application.passwordless_otp_check import PasswordlessOtpCheck
from app.modules.identity.application.personal_tokens import (
    CreatePersonalToken,
    ListPersonalTokens,
    RevokeAdmissionTokens,
    RevokePersonalToken,
)
from app.modules.identity.application.photo_files import PhotoUrls
from app.modules.identity.application.public_api import (
    IdentityCommandsImpl,
    IdentityDirectoryImpl,
)
from app.modules.identity.application.purge_deleted_users import PurgeDeletedUsers
from app.modules.identity.application.purge_mcp_call_log import PurgeMcpCallLog
from app.modules.identity.application.refresh_tokens import RefreshTokens
from app.modules.identity.application.remove_user_photo import RemoveUserPhoto
from app.modules.identity.application.request_email_change import RequestEmailChange
from app.modules.identity.application.request_login_otp import RequestLoginOtp
from app.modules.identity.application.request_otp_reset import RequestOtpReset
from app.modules.identity.application.request_password_reset import (
    RequestPasswordReset,
)
from app.modules.identity.application.request_telegram_otp import RequestTelegramOtp
from app.modules.identity.application.resolve_emis_login import ResolveEmisLogin
from app.modules.identity.application.restore_account import (
    DeclineAccountRestore,
    RestoreAccountAtLogin,
    RestoreOffer,
)
from app.modules.identity.application.resume_mail import ResumeMail
from app.modules.identity.application.revoke_access import AccessRevoker
from app.modules.identity.application.revoke_connector import RevokeConnector
from app.modules.identity.application.revoke_other_sessions import RevokeOtherSessions
from app.modules.identity.application.revoke_session import RevokeSession
from app.modules.identity.application.revoke_user_sessions import RevokeUserSessions
from app.modules.identity.application.route_consent_request import RouteConsentRequest
from app.modules.identity.application.route_login_request import RouteLoginRequest
from app.modules.identity.application.route_logout_request import RouteLogoutRequest
from app.modules.identity.application.send_consent_otp import SendConsentOtp
from app.modules.identity.application.send_login_reminder import SendLoginReminder
from app.modules.identity.application.set_user_photo import SetUserPhoto
from app.modules.identity.application.start_login_session import LoginSessionStarter
from app.modules.identity.application.step_up import StepUp
from app.modules.identity.application.suspend_mail import SuspendMail
from app.modules.identity.application.sync_gemini_redirect import SyncGeminiRedirect
from app.modules.identity.application.telegram_login import TelegramLogin
from app.modules.identity.application.telegram_onboarding import (
    INVITE_TTL,
    LINK_CODE_TTL,
    OnboardingLink,
    TelegramOnboarding,
)
from app.modules.identity.application.telegram_status import TelegramStatus
from app.modules.identity.application.unblock_user import UnblockUser
from app.modules.identity.application.unlink_telegram_account import (
    UnlinkTelegramAccount,
)
from app.modules.identity.application.update_preferences import UpdatePreferences
from app.modules.identity.application.update_teacher import UpdateTeacher
from app.modules.identity.application.update_telegram_account import (
    UpdateTelegramAccount,
)
from app.modules.identity.application.update_user import UpdateUser
from app.modules.identity.application.vault_unseal import GetVaultStatus, UnsealVault
from app.modules.identity.application.verify_oauth_client import VerifyOAuthClient
from app.modules.identity.infrastructure.access_token_verifier import (
    HydraAccessTokenVerifier,
)
from app.modules.identity.infrastructure.argon2_hasher import Argon2PasswordHasher
from app.modules.identity.infrastructure.connector_token_verifier import (
    DbConnectorTokenVerifier,
)
from app.modules.identity.infrastructure.emis.pending_store import RedisPendingStore
from app.modules.identity.infrastructure.emis.uow import EmisSqlUnitOfWork
from app.modules.identity.infrastructure.http_vault_seal import HttpVaultSeal
from app.modules.identity.infrastructure.hydra.jwks import JwksCache
from app.modules.identity.infrastructure.jwt_assertion import JoseAssertionSigner
from app.modules.identity.infrastructure.mailer.smtp import SmtpEmailSender
from app.modules.identity.infrastructure.otp_sender import ChannelOtpSender
from app.modules.identity.infrastructure.personal_token_verifier import (
    DbPersonalTokenVerifier,
)
from app.modules.identity.infrastructure.redis.auth_epoch_cache import (
    RedisAuthEpochCache,
)
from app.modules.identity.infrastructure.redis.login_throttle import RedisLoginThrottle
from app.modules.identity.infrastructure.redis.otp_store import RedisOtpStore
from app.modules.identity.infrastructure.redis.revocation_list import (
    RedisRevocationList,
)
from app.modules.identity.infrastructure.redis.scope_overlay_cache import (
    RedisScopeOverlayCache,
)
from app.modules.identity.infrastructure.redis.ticket_store import RedisTicketStore
from app.modules.identity.infrastructure.telegram.init_data import HmacInitDataVerifier
from app.modules.identity.infrastructure.uow import make_uow_factory
from app.modules.identity.infrastructure.vault.client import VaultCredentialStore
from app.modules.identity.infrastructure.webauthn_rp import PyWebAuthn
from app.modules.identity.ports.email_sender import EmailSender
from app.modules.identity.ports.hydra_gateway import HydraGateway
from app.modules.identity.ports.init_data_verifier import InitDataVerifier
from app.modules.identity.ports.otp_sender import OtpSender
from app.modules.identity.ports.password_hasher import PasswordHasher
from app.modules.identity.ports.secret_cipher import SecretCipher
from app.modules.identity.ports.unit_of_work import UowFactory
from app.modules.identity.ports.vault_seal import VaultSeal
from app.modules.identity.ports.webauthn import WebAuthn
from app.modules.identity.wiring_factors import FactorServices, build_factors
from app.shared.contracts.files import FilesApi
from app.shared.contracts.notify import TelegramSender
from app.shared.contracts.privacy import ErasureGateway
from app.shared.features import Feature, is_enabled
from app.shared.redis_util import RedisKeyLock
from app.shared.wiring import ModuleDeps


@dataclass(slots=True)
class AuthServices:
    """Use cases of the login app, token handler, account pages and Administration."""

    # - - - Contracts and ports for other modules - - -
    directory: IdentityDirectoryImpl
    commands: IdentityCommandsImpl
    token_verifier: HydraAccessTokenVerifier
    connector_verifier: DbConnectorTokenVerifier
    login_acceptor: LoginAcceptorImpl
    account_revoker: AccountRevokerImpl
    account_control: AccountControlImpl
    email_sender: EmailSender
    otp_store: RedisOtpStore
    otp_sender: OtpSender
    hasher: PasswordHasher
    signer: JoseAssertionSigner
    uow_factory: UowFactory
    photo_urls: PhotoUrls
    # - - - Login app - - -
    get_login_info: GetLoginInfo
    log_in_with_password: LogInWithPassword
    log_in_with_new_password: LogInWithNewPassword
    request_login_otp: RequestLoginOtp
    resolve_emis_login: ResolveEmisLogin
    log_in_with_emis_id: LogInWithEmisId
    log_in_with_otp: LogInWithOtp
    restore_account_at_login: RestoreAccountAtLogin
    decline_account_restore: DeclineAccountRestore
    get_consent_info: GetConsentInfo
    send_consent_otp: SendConsentOtp
    accept_consent: AcceptConsent
    accept_logout: AcceptLogout
    # - - - Hydra's login, consent and logout URLs (redirects only) - - -
    route_login_request: RouteLoginRequest
    route_consent_request: RouteConsentRequest
    route_logout_request: RouteLogoutRequest
    # - - - Token handler - - -
    exchange_code: ExchangeCode
    refresh_tokens: RefreshTokens
    log_out_client: LogOutClient
    exchange_telegram_init_data: ExchangeTelegramInitData
    handle_token_hook: HandleTokenHook
    # - - - Telegram - - -
    telegram_status: TelegramStatus
    request_telegram_otp: RequestTelegramOtp
    telegram_login: TelegramLogin
    # - - - Account - - -
    get_me: GetMe
    update_preferences: UpdatePreferences
    change_password: ChangePassword
    list_sessions: ListSessions
    revoke_session: RevokeSession
    revoke_other_sessions: RevokeOtherSessions
    list_telegram_accounts: ListTelegramAccounts
    update_telegram_account: UpdateTelegramAccount
    unlink_telegram_account: UnlinkTelegramAccount
    enable_otp: EnableOtp
    confirm_otp_enable: ConfirmOtpEnable
    disable_otp: DisableOtp
    request_email_change: RequestEmailChange
    confirm_email_change: ConfirmEmailChange
    list_activity: ListActivity
    step_up: StepUp
    telegram_onboarding: TelegramOnboarding
    list_connectors: ListConnectors
    offer_mcp_scopes: OfferMcpScopes
    decide_scope_offer: DecideScopeOffer
    list_scope_offers: ListScopeOffers
    list_mcp_activity: ListMcpActivity
    purge_mcp_call_log: PurgeMcpCallLog
    create_connector: CreateConnector
    personal_token_verifier: DbPersonalTokenVerifier
    create_personal_token: CreatePersonalToken
    list_personal_tokens: ListPersonalTokens
    revoke_personal_token: RevokePersonalToken
    revoke_admission_tokens: RevokeAdmissionTokens
    get_vault_status: GetVaultStatus
    unseal_vault: UnsealVault
    revoke_connector: RevokeConnector
    register_mcp_client: RegisterMcpClient
    sync_gemini_redirect: SyncGeminiRedirect
    mcp_clients: McpClients
    get_mcp_setup: GetMcpSetup
    connector_status: ConnectorStatus
    get_mcp_scopes: GetMcpScopes
    # - - - Recovery - - -
    request_password_reset: RequestPasswordReset
    confirm_password_reset: ConfirmPasswordReset
    request_otp_reset: RequestOtpReset
    confirm_otp_reset: ConfirmOtpReset
    cancel_otp_reset: CancelOtpReset
    apply_otp_resets: ApplyOtpResets
    send_login_reminder: SendLoginReminder
    # - - - Staff accounts - - -
    create_staff_account: CreateStaffAccount
    create_teacher: CreateTeacher
    create_invited_user: CreateInvitedUser
    activation_info: ActivationInfo
    activation_send_email_code: ActivationSendEmailCode
    activate_account: ActivateAccount
    # - - - Administration - - -
    list_users: ListUsers
    list_teachers: ListTeachers
    get_user_detail: GetUserDetail
    block_user: BlockUser
    unblock_user: UnblockUser
    change_roles: ChangeRoles
    manage_course_creators: ManageCourseCreators
    revoke_user_sessions: RevokeUserSessions
    admin_reset_password: AdminResetPassword
    admin_set_password: AdminSetPassword
    update_user: UpdateUser
    set_user_photo: SetUserPhoto
    remove_user_photo: RemoveUserPhoto
    admin_reset_otp: AdminResetOtp
    suspend_mail: SuspendMail
    resume_mail: ResumeMail
    update_teacher: UpdateTeacher
    deactivate_teacher: DeactivateTeacher
    list_audit: ListAudit
    list_oauth_clients: ListOAuthClients
    verify_oauth_client: VerifyOAuthClient
    purge_deleted_users: PurgeDeletedUsers
    deletion_telegram_notice: DeletionTelegramNotice
    # - - - Authenticator app and passkeys - - -
    factors: FactorServices


def build_auth(
    deps: ModuleDeps,
    *,
    hydra: HydraGateway,
    files: FilesApi,
    erasure: ErasureGateway,
    telegram_sender: TelegramSender | None = None,
    email_sender: EmailSender | None = None,
    hasher: PasswordHasher | None = None,
    init_data_verifier: InitDataVerifier | None = None,
    default_bot_token: Callable[[], Awaitable[str | None]] | None = None,
    otp_sender: OtpSender | None = None,
    uow_factory: UowFactory | None = None,
    cipher: SecretCipher | None = None,
    webauthn: WebAuthn | None = None,
    vault_seal: VaultSeal | None = None,
) -> AuthServices:
    """Build every identity auth service.

    ``telegram_sender`` (B8's aiogram sender) is wired by I1; without it codes go
    to email only. The other optional arguments replace infrastructure in tests.
    ``files`` holds the profile photos; it may be a late-bound proxy (the files
    module needs the academic terms, which need identity). ``default_bot_token``
    returns the default bot's token for the Mini App check; without it the
    ``TELEGRAM__BOT_TOKEN`` setting is used.
    """
    settings, clock, redis = deps.settings, deps.clock, deps.redis
    seal = vault_seal or HttpVaultSeal(settings.vault)
    uow_factory = uow_factory or make_uow_factory(deps)
    email = email_sender or SmtpEmailSender(
        settings=settings.smtp_out, i18n=deps.i18n, app_name=settings.public_app_name
    )
    hasher = hasher or Argon2PasswordHasher()
    env_token = settings.telegram.bot_token.get_secret_value() or None

    async def env_bot_token() -> str | None:
        return env_token

    verifier = init_data_verifier or HmacInitDataVerifier(
        token=default_bot_token or env_bot_token, clock=clock
    )
    otp_store = RedisOtpStore(redis)
    tickets = RedisTicketStore(redis)
    revocations = RedisRevocationList(redis)
    epochs = RedisAuthEpochCache(redis)
    throttle = RedisLoginThrottle(redis)
    limiter = deps.rate_limiter
    otp_sender = otp_sender or ChannelOtpSender(
        uow_factory=uow_factory,
        email=email,
        telegram=telegram_sender,
        i18n=deps.i18n,
        redis=redis,
        clock=clock,
        id_app_url=settings.urls.id,
        app_name=settings.public_app_name,
    )
    otp = OtpService(otp_store=otp_store, otp_sender=otp_sender, email=email)
    cipher = cipher or VaultCredentialStore(settings.vault)
    totp = TotpVerifier(cipher=cipher, clock=clock)
    revoker = AccessRevoker(
        revocations=revocations, epochs=epochs, hydra=hydra, clock=clock
    )
    account_revoker = AccountRevokerImpl(uow_factory=uow_factory, revoker=revoker)
    deletion_notice = DeletionTelegramNotice(
        uow_factory=uow_factory,
        telegram=telegram_sender,
        i18n=deps.i18n,
        id_app_url=settings.urls.id,
    )
    account_control = AccountControlImpl(
        uow_factory=uow_factory,
        revoker=account_revoker,
        telegram_notice=deletion_notice,
        email=email,
        clock=clock,
        retention_days=settings.identity.account_deletion_days,
    )
    restore_offer = RestoreOffer(
        tickets=tickets,
        clock=clock,
        retention_days=settings.identity.account_deletion_days,
    )
    signer = JoseAssertionSigner(
        private_key_pem=settings.jwt_bearer.private_key_pem.get_secret_value(),
        key_id=settings.jwt_bearer.key_id,
        issuer=settings.jwt_bearer.issuer,
        token_url=f"{settings.hydra.issuer.rstrip('/')}/oauth2/token",
        clock=clock,
    )
    remember_days = settings.identity.remember_days
    starter = LoginSessionStarter(
        hydra=hydra, clock=clock, tickets=tickets, remember_days=remember_days
    )
    authenticator = PasswordAuthenticator(hasher=hasher, throttle=throttle, clock=clock)
    limits = settings.limits
    passwordless = PasswordlessOtpCheck(
        otp=otp, throttle=throttle, failures_per_day=limits.otp_failures_per_day
    )
    auto_accept = AutoAcceptConsent(uow_factory=uow_factory, hydra=hydra, clock=clock)
    revoke_connector = RevokeConnector(
        uow_factory=uow_factory, hydra=hydra, revocations=revocations, clock=clock
    )
    init_max_age = timedelta(seconds=settings.telegram.init_data_max_age_seconds)
    links = ActivationLinks(clock=clock, email=email, id_app_url=settings.urls.id)
    users = ListUsers(uow_factory=uow_factory)
    change_roles = ChangeRoles(uow_factory=uow_factory, revoker=revoker)
    update_prefs = UpdatePreferences(uow_factory=uow_factory)
    creator = CreateStaffAccount(uow_factory=uow_factory, links=links)
    onboarding = TelegramOnboarding(
        store=RedisPendingStore(
            redis, prefix="tg-onboarding", model=OnboardingLink, ttl=LINK_CODE_TTL
        ),
        invites=RedisPendingStore(
            redis, prefix="tg-invite", model=OnboardingLink, ttl=INVITE_TTL
        ),
        uow_factory=uow_factory,
        linker=LinkTelegramAccount(email=email, clock=clock),
        verifier=verifier,
        max_age=init_max_age,
    )
    photo_urls = PhotoUrls(files=files)

    async def load_epoch(user_id: UUID) -> int | None:
        async with uow_factory() as uow:
            return await uow.users.get_epoch(user_id)

    token_verifier = HydraAccessTokenVerifier(
        jwks=JwksCache(
            public_url=settings.hydra.public_url,
            ttl_seconds=settings.hydra.jwks_cache_seconds,
            clock=clock,
        ),
        issuer=settings.hydra.issuer,
        epochs=epochs,
        revocations=revocations,
        load_epoch=load_epoch,
        clock=clock,
    )
    login_info = GetLoginInfo(
        uow_factory=uow_factory,
        hydra=hydra,
        clock=clock,
        tickets=tickets,
        remember_days=remember_days,
    )
    login_acceptor = LoginAcceptorImpl(
        uow_factory=uow_factory, hydra=hydra, starter=starter
    )
    accept_logout = AcceptLogout(
        uow_factory=uow_factory, hydra=hydra, revocations=revocations, clock=clock
    )
    request_login_otp = RequestLoginOtp(
        uow_factory=uow_factory,
        otp=otp,
        throttle=throttle,
        rate_limiter=limiter,
        clock=clock,
        codes_per_hour=limits.otp_codes_per_hour,
        failures_per_day=limits.otp_failures_per_day,
    )
    resolve_emis_login = ResolveEmisLogin(
        teacher_uow_factory=uow_factory,
        uow_factory=lambda: EmisSqlUnitOfWork(
            deps.sessionmaker,
            deps.outbox_writer,
            deps.audit_writer,
            deps.outbox_committed_hook,
        ),
        rate_limiter=limiter,
    )
    log_in_with_password = LogInWithPassword(
        uow_factory=uow_factory,
        hydra=hydra,
        authenticator=authenticator,
        rate_limiter=limiter,
        tickets=tickets,
        otp=otp,
        starter=starter,
        change_password_on_login=is_enabled(settings, Feature.CHANGE_PASSWORD_ON_LOGIN),
        restore_offer=restore_offer,
    )
    log_in_with_emis_id = LogInWithEmisId(
        resolver=resolve_emis_login, password=log_in_with_password
    )
    return AuthServices(
        directory=IdentityDirectoryImpl(
            uow_factory=uow_factory, clock=clock, photos=photo_urls
        ),
        commands=IdentityCommandsImpl(
            uow_factory=uow_factory,
            clock=clock,
            preferences=update_prefs,
            revoker=revoker,
            kicker=deps.kicker,
        ),
        token_verifier=token_verifier,
        connector_verifier=DbConnectorTokenVerifier(
            uow_factory=uow_factory, clock=clock
        ),
        login_acceptor=login_acceptor,
        account_revoker=account_revoker,
        account_control=account_control,
        email_sender=email,
        otp_store=otp_store,
        otp_sender=otp_sender,
        hasher=hasher,
        signer=signer,
        uow_factory=uow_factory,
        photo_urls=photo_urls,
        get_login_info=login_info,
        log_in_with_password=log_in_with_password,
        log_in_with_emis_id=log_in_with_emis_id,
        resolve_emis_login=resolve_emis_login,
        log_in_with_new_password=LogInWithNewPassword(
            uow_factory=uow_factory,
            hydra=hydra,
            hasher=hasher,
            tickets=tickets,
            starter=starter,
        ),
        request_login_otp=request_login_otp,
        log_in_with_otp=LogInWithOtp(
            uow_factory=uow_factory,
            hydra=hydra,
            otp=otp,
            passwordless=passwordless,
            tickets=tickets,
            starter=starter,
            rate_limiter=limiter,
            restore_offer=restore_offer,
        ),
        restore_account_at_login=RestoreAccountAtLogin(
            uow_factory=uow_factory,
            hydra=hydra,
            tickets=tickets,
            starter=starter,
            erasure=erasure,
        ),
        decline_account_restore=DeclineAccountRestore(hydra=hydra, tickets=tickets),
        get_consent_info=GetConsentInfo(
            uow_factory=uow_factory,
            hydra=hydra,
            auto_accept=auto_accept,
            mcp_base=settings.urls.mcp,
        ),
        send_consent_otp=SendConsentOtp(
            uow_factory=uow_factory,
            hydra=hydra,
            otp=otp,
            rate_limiter=limiter,
            mcp_base=settings.urls.mcp,
        ),
        accept_consent=AcceptConsent(
            uow_factory=uow_factory,
            hydra=hydra,
            otp=otp,
            auto_accept=auto_accept,
            clock=clock,
            mcp_base=settings.urls.mcp,
        ),
        accept_logout=accept_logout,
        route_login_request=RouteLoginRequest(
            hydra=hydra,
            login_info=login_info,
            id_url=settings.urls.id,
            lms_url=settings.urls.lms,
        ),
        route_consent_request=RouteConsentRequest(
            hydra=hydra, auto_accept=auto_accept, id_url=settings.urls.id
        ),
        route_logout_request=RouteLogoutRequest(
            accept_logout=accept_logout, id_url=settings.urls.id
        ),
        exchange_code=ExchangeCode(hydra=hydra),
        refresh_tokens=RefreshTokens(uow_factory=uow_factory, hydra=hydra, clock=clock),
        log_out_client=LogOutClient(
            uow_factory=uow_factory,
            hydra=hydra,
            revocations=revocations,
            clock=clock,
            # The browser follows this URL: the public issuer, not the internal address.
            logout_url=f"{settings.hydra.issuer.rstrip('/')}/oauth2/sessions/logout",
        ),
        exchange_telegram_init_data=ExchangeTelegramInitData(
            uow_factory=uow_factory,
            hydra=hydra,
            verifier=verifier,
            signer=signer,
            clock=clock,
            rate_limiter=limiter,
        ),
        handle_token_hook=HandleTokenHook(
            uow_factory=uow_factory, signer=signer, clock=clock
        ),
        telegram_status=TelegramStatus(
            uow_factory=uow_factory, verifier=verifier, max_age=init_max_age
        ),
        request_telegram_otp=RequestTelegramOtp(
            verifier=verifier,
            request_login_otp=request_login_otp,
            max_age=init_max_age,
        ),
        telegram_login=TelegramLogin(
            uow_factory=uow_factory,
            verifier=verifier,
            authenticator=authenticator,
            passwordless=passwordless,
            otp=otp,
            linker=LinkTelegramAccount(email=email, clock=clock),
            max_age=init_max_age,
            totp=totp,
            rate_limiter=limiter,
        ),
        telegram_onboarding=onboarding,
        get_me=GetMe(
            uow_factory=uow_factory,
            mail_domain=settings.smtp_out.mail_domain,
            photos=photo_urls,
        ),
        update_preferences=update_prefs,
        change_password=ChangePassword(
            uow_factory=uow_factory,
            hasher=hasher,
            revoker=revoker,
            rate_limiter=limiter,
        ),
        list_sessions=ListSessions(uow_factory=uow_factory, clock=clock),
        revoke_session=RevokeSession(uow_factory=uow_factory, revoker=revoker),
        revoke_other_sessions=RevokeOtherSessions(
            uow_factory=uow_factory, revoker=revoker
        ),
        list_telegram_accounts=ListTelegramAccounts(uow_factory=uow_factory),
        update_telegram_account=UpdateTelegramAccount(uow_factory=uow_factory),
        unlink_telegram_account=UnlinkTelegramAccount(uow_factory=uow_factory),
        enable_otp=EnableOtp(uow_factory=uow_factory, otp=otp, tickets=tickets),
        confirm_otp_enable=ConfirmOtpEnable(
            uow_factory=uow_factory, otp=otp, tickets=tickets
        ),
        disable_otp=DisableOtp(
            uow_factory=uow_factory, hasher=hasher, rate_limiter=limiter
        ),
        request_email_change=RequestEmailChange(
            uow_factory=uow_factory,
            hasher=hasher,
            otp=otp,
            tickets=tickets,
            rate_limiter=limiter,
        ),
        confirm_email_change=ConfirmEmailChange(
            uow_factory=uow_factory, otp=otp, tickets=tickets, email=email, clock=clock
        ),
        list_activity=ListActivity(uow_factory=uow_factory),
        step_up=StepUp(uow_factory=uow_factory, otp=otp),
        list_connectors=ListConnectors(uow_factory=uow_factory),
        offer_mcp_scopes=OfferMcpScopes(uow_factory=uow_factory, clock=clock),
        decide_scope_offer=DecideScopeOffer(
            uow_factory=uow_factory,
            clock=clock,
            overlay_cache=RedisScopeOverlayCache(redis),
        ),
        list_scope_offers=ListScopeOffers(uow_factory=uow_factory, clock=clock),
        list_mcp_activity=ListMcpActivity(uow_factory=uow_factory, clock=clock),
        purge_mcp_call_log=PurgeMcpCallLog(
            uow_factory=uow_factory,
            clock=clock,
            retention_days=settings.mcp.call_log_retention_days,
        ),
        create_connector=CreateConnector(uow_factory=uow_factory, otp=otp, clock=clock),
        personal_token_verifier=DbPersonalTokenVerifier(
            uow_factory=uow_factory, clock=clock
        ),
        create_personal_token=CreatePersonalToken(
            uow_factory=uow_factory, otp=otp, clock=clock
        ),
        list_personal_tokens=ListPersonalTokens(uow_factory=uow_factory),
        revoke_personal_token=RevokePersonalToken(uow_factory=uow_factory, clock=clock),
        revoke_admission_tokens=RevokeAdmissionTokens(
            uow_factory=uow_factory, clock=clock
        ),
        get_vault_status=GetVaultStatus(seal=seal),
        unseal_vault=UnsealVault(
            uow_factory=uow_factory, seal=seal, rate_limiter=limiter
        ),
        revoke_connector=revoke_connector,
        sync_gemini_redirect=SyncGeminiRedirect(hydra=hydra),
        register_mcp_client=RegisterMcpClient(
            hydra=hydra,
            rate_limiter=limiter,
            extra_redirects=tuple(settings.identity.mcp_extra_redirect_uris),
        ),
        mcp_clients=McpClients(
            uow_factory=uow_factory,
            hydra=hydra,
            revoke_connector=revoke_connector,
            lock=RedisKeyLock(redis),
            extra_redirects=tuple(settings.identity.mcp_extra_redirect_uris),
        ),
        get_mcp_setup=GetMcpSetup(
            endpoints=McpEndpoints(
                issuer=settings.hydra.issuer,
                api_url=settings.urls.api,
                mcp_base=settings.urls.mcp,
            )
        ),
        get_mcp_scopes=GetMcpScopes(),
        connector_status=ConnectorStatus(uow_factory=uow_factory),
        request_password_reset=RequestPasswordReset(
            uow_factory=uow_factory, otp=otp, rate_limiter=limiter
        ),
        confirm_password_reset=ConfirmPasswordReset(
            uow_factory=uow_factory,
            otp=otp,
            hasher=hasher,
            revoker=revoker,
            rate_limiter=limiter,
            throttle=throttle,
            login_acceptor=login_acceptor,
        ),
        request_otp_reset=RequestOtpReset(
            uow_factory=uow_factory, otp=otp, rate_limiter=limiter
        ),
        confirm_otp_reset=ConfirmOtpReset(
            uow_factory=uow_factory,
            otp=otp,
            clock=clock,
            rate_limiter=limiter,
            throttle=throttle,
        ),
        cancel_otp_reset=CancelOtpReset(uow_factory=uow_factory, email=email),
        apply_otp_resets=ApplyOtpResets(uow_factory=uow_factory, clock=clock),
        send_login_reminder=SendLoginReminder(
            uow_factory=uow_factory, email=email, rate_limiter=limiter
        ),
        create_staff_account=creator,
        create_teacher=CreateTeacher(creator=creator),
        create_invited_user=CreateInvitedUser(
            uow_factory=uow_factory,
            onboarding=onboarding,
            bot_username=settings.telegram.bot_username,
        ),
        activation_info=ActivationInfo(uow_factory=uow_factory, clock=clock),
        activation_send_email_code=ActivationSendEmailCode(
            uow_factory=uow_factory,
            otp=otp,
            tickets=tickets,
            rate_limiter=limiter,
            clock=clock,
        ),
        activate_account=ActivateAccount(
            uow_factory=uow_factory,
            hasher=hasher,
            otp=otp,
            tickets=tickets,
            revoker=revoker,
            clock=clock,
            urls={
                "admin": settings.urls.admin,
                "staff": settings.urls.staff,
                "sp": settings.urls.sp,
            },
        ),
        list_users=users,
        list_teachers=ListTeachers(users=users),
        get_user_detail=GetUserDetail(
            uow_factory=uow_factory,
            clock=clock,
            mail_domain=settings.smtp_out.mail_domain,
        ),
        block_user=BlockUser(uow_factory=uow_factory, revoker=revoker),
        unblock_user=UnblockUser(uow_factory=uow_factory),
        change_roles=change_roles,
        manage_course_creators=ManageCourseCreators(
            users=users, change_roles=change_roles
        ),
        revoke_user_sessions=RevokeUserSessions(
            uow_factory=uow_factory, revoker=revoker
        ),
        admin_reset_password=AdminResetPassword(uow_factory=uow_factory, links=links),
        admin_set_password=AdminSetPassword(
            uow_factory=uow_factory, hasher=hasher, revoker=revoker
        ),
        update_user=UpdateUser(
            uow_factory=uow_factory, links=links, clock=clock, revoker=revoker
        ),
        set_user_photo=SetUserPhoto(
            uow_factory=uow_factory, files=files, urls=photo_urls
        ),
        remove_user_photo=RemoveUserPhoto(uow_factory=uow_factory, files=files),
        admin_reset_otp=AdminResetOtp(uow_factory=uow_factory),
        suspend_mail=SuspendMail(uow_factory=uow_factory, clock=clock),
        resume_mail=ResumeMail(uow_factory=uow_factory),
        update_teacher=UpdateTeacher(uow_factory=uow_factory, links=links),
        deactivate_teacher=DeactivateTeacher(
            uow_factory=uow_factory, revoker=revoker, kicker=deps.kicker
        ),
        list_audit=ListAudit(uow_factory=uow_factory),
        list_oauth_clients=ListOAuthClients(uow_factory=uow_factory, hydra=hydra),
        verify_oauth_client=VerifyOAuthClient(uow_factory=uow_factory, hydra=hydra),
        purge_deleted_users=PurgeDeletedUsers(uow_factory=uow_factory, clock=clock),
        deletion_telegram_notice=deletion_notice,
        factors=build_factors(
            uow_factory=uow_factory,
            hydra=hydra,
            cipher=cipher,
            webauthn=webauthn or PyWebAuthn.for_url(settings.urls.id),
            tickets=tickets,
            starter=starter,
            rate_limiter=limiter,
            clock=clock,
            restore_offer=restore_offer,
        ),
    )
