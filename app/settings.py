"""Process settings read from environment variables (prefix IHSP_, nested by __)."""

import urllib.parse
from functools import cache
from pathlib import Path
from typing import Literal

from app.settings_admission import AdmissionSettings
from app.settings_ai import AiSettings, fold_deprecated
from app.settings_features import FeaturesSettings
from app.settings_web_search import WebSearchSettings
from app.shared.ai_tasks import AiTask, ModelProfile
from app.shared.brand import DEFAULT_APP_NAME, BrandSettings
from app.shared.client_ip import IPNetwork, parse_trusted_proxies
from app.shared.versions import compare_versions, parse_version

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import (
    BaseModel,
    Field,
    PrivateAttr,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SERVICE_TOKEN = "dev-service-token"
DEV_VAULT_TOKEN = "dev-root"
DEV_S3_SECRET = "minio12345"
DEV_BOT_TOKEN = "000:dev"
DEV_S3_ACCESS_KEY = "minio"
DEV_DATABASE_URL = "postgresql+asyncpg://ihsp:ihsp@localhost:5433/ihsp"

# Processes that hold EMIS secrets (Vault AppRole) and the JWT-bearer signing key. The
# others (api, bot, mail, scheduler, migrate) never see either in production.
SECRET_HOLDING_PROCESSES = frozenset(
    {"identity", "worker", "all", "create-user", "seed-demo", "seed-review"}
)

# Processes that call OpenRouter and Exa (the other processes get neither key), and the
# one that registers the Telegram webhook.
AI_KEY_PROCESSES = frozenset({"api", "worker", "all"})
WEBHOOK_PROCESSES = frozenset({"bot", "all"})


@cache
def _ephemeral_private_key() -> str:
    """Generate one RSA key per process for dev and test (never used in prod)."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return pem.decode()


class DatabaseSettings(BaseModel):
    """PostgreSQL connection."""

    url: str = "postgresql+asyncpg://ihsp:ihsp@localhost:5433/ihsp"
    """SQLAlchemy URL of the main database; always `postgresql+asyncpg://`."""

    pool_size: int = 10
    """Connections kept open per process."""


class RedisSettings(BaseModel):
    """Redis connection (cache, rate limits, FSM, taskiq broker)."""

    url: str = "redis://localhost:6380/0"
    """Redis URL (cache, rate limits, bot state, task broker)."""


class S3Settings(BaseModel):
    """S3-compatible object storage."""

    endpoint_url: str = "http://localhost:9000"
    """Internal endpoint that does the real object I/O."""

    public_endpoint_url: str = "http://localhost:9000"  # host in presigned URLs
    """Endpoint written into presigned URLs; browsers must reach it."""

    region: str = "us-east-1"
    """S3 region name."""

    access_key: str = "minio"
    """S3 access key id."""

    secret_key: SecretStr = SecretStr(DEV_S3_SECRET)
    """S3 secret key. REQUIRED IN PROD: the development value is refused."""

    bucket: str = "ihsp-dev"
    """Bucket for files and exports."""

    @model_validator(mode="after")
    def _endpoints_are_origins(self) -> "S3Settings":
        """Fail fast on endpoint paths: the bucket belongs in S3__BUCKET."""
        endpoint = _endpoint_path(self.endpoint_url, "S3__ENDPOINT_URL")
        public = _endpoint_path(self.public_endpoint_url, "S3__PUBLIC_ENDPOINT_URL")
        if endpoint != public:
            raise ValueError(
                "S3__ENDPOINT_URL and S3__PUBLIC_ENDPOINT_URL must have the same path "
                f"(got {endpoint!r} and {public!r}); both should be scheme://host"
            )
        if "/" in self.bucket or not self.bucket:
            raise ValueError(
                "S3__BUCKET must be a bare bucket name without '/'; put the bucket "
                "there, not in S3__ENDPOINT_URL (endpoint = scheme://host, "
                "bucket = the provider bucket name)"
            )
        return self


def _endpoint_path(url: str, name: str) -> str:
    """Return the path of an S3 endpoint; raise when it is not a bare scheme://host."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError(f"{name} must be an http(s)://host URL, got {url!r}")
    path = parts.path.rstrip("/")
    if path or parts.query or parts.fragment:
        raise ValueError(
            f"{name} must be scheme://host only, got a path {path or parts.query!r} "
            f"in {url!r}; set endpoint = scheme://host (e.g. "
            "https://storage.cloupard.uz) and the provider bucket name in S3__BUCKET"
        )
    return path


class VaultSettings(BaseModel):
    """HashiCorp Vault (EMIS passwords)."""

    url: str = "http://localhost:8200"
    """Vault address (stores the EMIS passwords)."""

    token: SecretStr | None = SecretStr(DEV_VAULT_TOKEN)  # dev only
    """Development root token; in production leave empty and use AppRole."""

    role_id: str | None = None
    """AppRole role id. REQUIRED IN PROD for the identity and worker processes."""

    secret_id: SecretStr | None = None
    """AppRole secret id. REQUIRED IN PROD for the identity and worker processes."""

    verify: bool | str = True
    """TLS verification: `true`, `false` or the path of a CA bundle."""

    transit_key: str = "emis-passwords"
    """Transit key that encrypts the EMIS passwords."""

    kv_mount: str = "secret"
    """KV v2 mount that holds the encrypted passwords."""

    kv_prefix: str = "emis"
    """Path prefix inside the KV mount."""

    @field_validator("verify", mode="before")
    @classmethod
    def _bool_from_env(cls, value: object) -> object:
        if isinstance(value, str) and value.lower() in {"true", "false"}:
            return value.lower() == "true"
        return value

    @field_validator("token", "secret_id", mode="before")
    @classmethod
    def _empty_is_none(cls, value: object) -> object:
        return None if value == "" else value


class BotVaultSettings(VaultSettings):
    """Vault access for the Telegram bot tokens (a separate AppRole, `telegram-bots`).

    The api (Administration), bot and worker (notifications) processes read the
    tokens; they never get the identity AppRole that opens the EMIS secrets.
    """

    kv_prefix: str = "telegram-bots"
    """Path prefix inside the KV mount; one secret per bot id."""


class EssayVaultSettings(VaultSettings):
    """Vault access for the per-student essay keys (AppRole `admission-essays`).

    The api and worker processes hold one data key per student under the prefix;
    the identity AppRole that opens the EMIS secrets is never needed for essays.
    """

    kv_prefix: str = "admission-essays"
    """Path prefix inside the KV mount; one secret per student id."""


class AiConnectorVaultSettings(VaultSettings):
    """Vault access for the AI connector keys (AppRole `ai-connectors`).

    Keys of connectors added on the admin AI page live under the prefix, one secret per
    connector id. Off by default: then only the connectors made from the environment
    (`OPENROUTER__*`, `ANTHROPIC__*`, `EXA__*`) work and a key cannot be saved.
    """

    enabled: bool = False
    """True: administrators may save connector keys in Vault."""

    kv_prefix: str = "ai/connectors"
    """Path prefix inside the KV mount; one secret per connector id."""


class HydraSettings(BaseModel):
    """Ory Hydra endpoints."""

    public_url: str = "http://localhost:4444"
    """Hydra public API (token endpoint, JWKS)."""

    admin_url: str = "http://localhost:4445"
    """Hydra admin API (login and consent handling)."""

    issuer: str = (
        "http://localhost:4444/"  # with the slash, as in Hydra urls.self.issuer
    )
    """Token issuer, with the trailing slash exactly as in Hydra `urls.self.issuer`."""

    jwks_cache_seconds: int = 300
    """How long the verifier caches Hydra's signing keys."""


class JwtBearerSettings(BaseModel):
    """Key that signs identity's own JWT bearer assertions."""

    issuer: str = "ihsp-identity"
    """`iss` claim of the JWT-bearer assertions identity signs."""

    key_id: str = "ihsp-identity-1"
    """`kid` header of those assertions."""

    private_key_path: str | None = None
    """File with the PEM private key. Dev and test generate a key when none is set."""

    # Dev and test generate one in-memory key per process when nothing is set.
    private_key_pem: SecretStr = SecretStr("")
    """The PEM private key itself (wins over the path). REQUIRED IN PROD, with the
    path as the alternative."""

    _ephemeral: bool = PrivateAttr(default=False)

    @property
    def ephemeral(self) -> bool:
        """True when the key was generated in memory (never acceptable in prod)."""
        return self._ephemeral

    @model_validator(mode="after")
    def _load_key(self) -> "JwtBearerSettings":
        if self.private_key_pem.get_secret_value():
            return self
        if self.private_key_path:
            try:
                pem = Path(self.private_key_path).read_text(encoding="utf-8")
            except OSError as exc:
                raise ValueError(
                    f"cannot read JWT_BEARER__PRIVATE_KEY_PATH: {exc}"
                ) from exc
            self.private_key_pem = SecretStr(pem)
        else:
            self.private_key_pem = SecretStr(_ephemeral_private_key())
            self._ephemeral = True
        return self


class TokensSettings(BaseModel):
    """Access and refresh token handling."""

    access_ttl_seconds: int = 600
    """Lifetime of an access token."""

    refresh_cookie_secure: bool = False  # dev
    """Mark the refresh cookie `Secure`. REQUIRED IN PROD (must be true)."""

    refresh_cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    """`SameSite` of the refresh cookie. `lax` suits the apps and the API on
    subdomains of one site (prod: *.ihsu.uz). `none` (needs `Secure`) is only for
    local development, where `*.localhost` hosts count as different sites; refused
    in prod."""

    cookie_prefix: str = "rt_"
    """Name prefix of the refresh cookie (followed by the client id)."""

    service_token: SecretStr = SecretStr(DEV_SERVICE_TOKEN)  # worker -> identity
    """Shared token for calls between processes. REQUIRED IN PROD: the development
    value is refused."""


class TelegramSettings(BaseModel):
    """Telegram bot."""

    bot_token: SecretStr = SecretStr(DEV_BOT_TOKEN)
    """Bot token from BotFather."""

    bot_username: str = "ihspbot"
    """Bot username without the @."""

    mode: Literal["polling", "webhook", "fake"] = "fake"
    """`polling`, `webhook` or `fake` (no Telegram at all)."""

    webhook_url: str | None = None
    """Public webhook URL when `MODE=webhook`."""

    webhook_secret: SecretStr | None = None
    """Secret Telegram sends back in the webhook header."""

    admin_chat_id: int | None = None
    """Chat that receives operational alerts; empty disables them."""

    init_data_max_age_seconds: int = 3600
    """How old Mini App `initData` may be."""

    guest_daily_messages: int = 20
    """Soft limit: guest assistant questions per Telegram user per day."""

    guest_messages_per_minute: int = 4
    """Rate limit: guest assistant questions per Telegram user per minute."""

    guest_global_daily_messages: int = 2000
    """Cost ceiling: guest assistant questions of all guests together per day."""

    guest_chat_global_daily_messages: int = 1000
    """Cost ceiling: guest-chat answers (@mentions in any chat) of everyone per day."""

    guest_chat_messages_per_minute: int = 10
    """Rate limit: guest-chat answers per chat per minute."""


class BotSettings(BaseModel):
    """Bot output features."""

    widgets_enabled: bool = False
    """Send OpenUI blocks as Telegram widgets (Bot API 10.4 `sendWidget`) in private
    chats; the Markdown rendering stays the fallback. Off by default."""


class EmisSettings(BaseModel):
    """EMIS client and the identity-process gateway."""

    mode: Literal["real", "fake"] = "fake"
    """`real` talks to EMIS; `fake` uses canned data."""

    base_url: str = "https://emis.edu.uz/api/v1/"
    """EMIS API root."""

    profile_path: str = "student-profiles/profile/"  # spec open question 9
    """Path of the student profile endpoint under the base URL."""

    institution_id: int = 10815
    """EMIS id of the institution."""

    concurrency: int = 20
    """Parallel EMIS requests."""

    request_delay_ms: int = 0
    """Pause between EMIS requests (milliseconds)."""

    max_qps: int = Field(default=3, ge=1, le=100)
    """EMIS requests a second, across all processes (a shared Redis limit)."""

    file_max_qps: int = Field(default=1, ge=1, le=100)
    """Material downloads a second from EMIS and its CDN, across all processes."""

    download_hosts: list[str] = ["emis.edu.uz", "cdn-emis.edu.uz"]
    """Hosts (and their subdomains) material downloads may fetch from, redirects
    included; the EMIS API host is always allowed. IP addresses are refused."""

    download_concurrency: int = 6
    """Parallel material downloads of one student's import (EMIS politeness)."""

    group_concurrency: int = 3
    """Groups whose materials an admin re-sync pulls at the same time."""

    proxy: str = ""
    """Egress proxy URL for EMIS and its CDN (`http://host:port`, `socks5://...`);
    empty goes direct. For when EMIS blocks the server address."""

    gateway_url: str = "http://localhost:8000/internal/emis"
    """Where other processes reach the identity-process EMIS gateway."""

    # EMIS topics, topic files, homework files and videos (the lesson plan) arrive
    # with the timetable; `EMIS__IMPORT_TOPICS=false` leaves them out. Times, rooms,
    # teachers, odd/even weeks, halves and the lesson kind are imported either way.
    import_topics: bool = True

    cache_ttl_seconds: int = Field(default=3600, ge=1, le=86400)
    """Seconds a cached EMIS student profile stays valid (Redis and in process)."""

    cache_maxsize: int = Field(default=512, ge=1, le=100000)
    """Profiles kept in the in-process LFU cache of one process."""


class OpenRouterSettings(BaseModel):
    """LLM gateway (connection only; models and parameters are in `AI__...`)."""

    mode: Literal["real", "fake"] = "fake"
    """`real` calls OpenRouter; `fake` answers from canned rules (no key needed)."""

    api_key: SecretStr | None = None
    """OpenRouter API key; required when `MODE=real`."""

    base_url: str = "https://openrouter.ai/api/v1"
    """OpenRouter API root."""

    model_student: str | None = None
    """Deprecated: use `AI__TASKS__STUDENT_CHAT__MODEL`."""

    model_student_smart: str | None = None
    """Deprecated: use `AI__TASKS__STUDENT_CHAT_SMART__MODEL`."""

    model_admin: str | None = None
    """Deprecated: use `AI__TASKS__ADMIN_CHAT__MODEL`."""

    model_notebook: str | None = None
    """Deprecated: use `AI__TASKS__NOTEBOOK_CHAT__MODEL` and the `STUDIO_*` tasks."""

    model_notebook_light: str | None = None
    """Deprecated: use `AI__TASKS__SOURCE_GUIDE__MODEL`, `..NOTEBOOK_SUMMARY__MODEL`."""

    notebook_data_collection: Literal["deny", "allow"] | None = None
    """Deprecated: use `AI__TASKS__<TASK>__DATA_COLLECTION` (notebook tasks)."""

    app_url: str = "https://my.ihsu.uz"
    """Sent to OpenRouter as the referring site (HTTP-Referer)."""

    app_title: str = "IHT"
    """Sent to OpenRouter as the application name (X-Title)."""

    timeout_seconds: int = 90
    """Timeout of assistant calls (notebooks use NOTEBOOKS__LLM_TIMEOUT_SECONDS)."""


class AnthropicSettings(BaseModel):
    """Direct Anthropic API: OpenRouter's fallback, or first for the mapped models."""

    mode: Literal["fallback", "default"] = "fallback"
    """`fallback`: OpenRouter first, Anthropic on a limit. `default`: mapped models
    go to Anthropic first, then OpenRouter on a rate limit, overload or 5xx."""

    api_key: SecretStr | None = None
    """Anthropic API key; without it there is no fallback (OpenRouter errors stay)."""

    fallback_enabled: bool = True
    """Retry on the other provider after a failure. In `default` mode, false makes
    the Anthropic errors final."""

    model_map: str = "anthropic/claude-haiku-5.5=claude-haiku-5-5"
    """`openrouter-id=anthropic-id` pairs, comma separated: the models to fall back."""

    @property
    def models(self) -> dict[str, str]:
        """The OpenRouter model id -> the Anthropic model id."""
        pairs = (
            item.split("=", 1) for item in self.model_map.split(",") if "=" in item
        )
        return {source.strip(): target.strip() for source, target in pairs}

    @property
    def active(self) -> bool:
        """True when calls may fall back to Anthropic."""
        key = self.api_key.get_secret_value() if self.api_key else ""
        enabled = self.mode == "default" or self.fallback_enabled
        return enabled and bool(key) and bool(self.models)


class ExaSettings(BaseModel):
    """Exa search API (`IHSP_EXA__...`): the web search of chat and Discover."""

    mode: Literal["real", "fake"] = "fake"
    """`real` calls Exa; `fake` answers with deterministic pages (no key needed)."""

    api_key: SecretStr | None = None
    """Exa API key, sent only in the `x-api-key` header; required when `MODE=real`."""

    base_url: str = "https://api.exa.ai"
    """Exa API root; a search is `POST {base_url}/search`."""

    search_type: str = Field(default="auto", min_length=1)
    """Exa search type: `auto` (Exa picks the best), `fast`, `neural`, `deep`, ..."""

    timeout_seconds: int = Field(default=30, ge=5, le=120)
    """Timeout of one search call; a slower answer is an empty result with a notice."""

    text_max_characters: int = Field(default=1500, ge=200, le=10000)
    """Longest excerpt of a page Exa returns (the text a chat answer reads)."""

    max_qps: int = Field(default=10, ge=1, le=100)
    """Searches per second our key may make, counted across all processes (Exa: 10)."""

    max_concurrent: int = Field(default=10, ge=1, le=100)
    """Searches in flight at once across all processes."""

    queue_timeout_seconds: float = Field(default=5.0, ge=0, le=60)
    """How long a search waits for a free slot before the student gets a busy answer."""

    local_min_similarity: float = Field(default=0.6, ge=0, le=1)
    """Cosine similarity a stored page needs to answer a search without Exa (0 to 1)."""

    page_text_chars: int = Field(default=2000, ge=200, le=8000)
    """Longest text kept of a stored page; title and text are embedded for search."""

    query_cache_days: int = Field(default=183, ge=0, le=366)
    """Days the results of a query are reused (0 switches the cache off). 183 is about
    one academic term."""

    page_retention_days: int = Field(default=183, ge=1, le=732)
    """Days a stored page is kept after it was last returned by Exa (about one academic
    term); a page returned again stays longer. A daily job deletes the older pages."""

    @field_validator("api_key", mode="before")
    @classmethod
    def _empty_is_none(cls, value: object) -> object:
        """An empty variable from a compose file means "no key"."""
        if isinstance(value, str) and not value.strip():
            return None
        return value


class ParallelSettings(BaseModel):
    """Parallel Search API (`IHSP_PARALLEL__...`): the first web search, Exa the second.

    A search goes to Parallel first and to Exa when Parallel fails, times out, is busy
    or finds nothing; a deep search asks both and merges the pages.
    """

    mode: Literal["live", "fake"] = "fake"
    """`live` calls Parallel; `fake` answers with deterministic pages (no key). Live
    without a key uses the free MCP endpoint (`KEYLESS`), or leaves Parallel off."""

    api_key: SecretStr | None = None
    """Parallel API key, sent only in the `x-api-key` header."""

    base_url: str = "https://api.parallel.ai"
    """Parallel API root; a search is `POST {base_url}/v1/search`."""

    keyless: bool = True
    """Live without a key searches through the free MCP endpoint; false leaves Parallel
    off then (every search goes to Exa)."""

    mcp_url: str = "https://search.parallel.ai/mcp"
    """The free keyless MCP endpoint (JSON-RPC `tools/call` of `web_search`)."""

    keyless_max_qps: int = Field(default=2, ge=1, le=100)
    """Searches per second through the keyless endpoint, across all processes."""

    search_mode: Literal["turbo", "fast", "basic", "advanced"] = "fast"
    """Parallel search `mode`: `turbo` and `fast` answer quickest, `advanced` digs."""

    timeout_seconds: int = Field(default=15, ge=3, le=120)
    """Timeout of one search call; a slower answer falls back to Exa."""

    max_results: int = Field(default=10, ge=1, le=40)
    """Most pages one Parallel search asks for (the call's own limit may be lower)."""

    max_qps: int = Field(default=10, ge=1, le=100)
    """Searches per second our key may make, counted across all processes."""

    max_concurrent: int = Field(default=10, ge=1, le=100)
    """Searches in flight at once across all processes."""

    queue_timeout_seconds: float = Field(default=2.0, ge=0, le=60)
    """How long a search waits for a free slot before it falls back to Exa."""

    @field_validator("api_key", mode="before")
    @classmethod
    def _empty_is_none(cls, value: object) -> object:
        """An empty variable from a compose file means "no key"."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def enabled(self) -> bool:
        """True when Parallel is asked: the fake, or a live key."""
        return self.mode == "fake" or self.api_key is not None or self.keyless


class NotebooksSettings(BaseModel):
    """Notebooks (NotebookLM-style) limits and switches."""

    enabled: bool = True
    """Older master switch of notebooks; both this and FEATURES__NOTEBOOKS must be
    true."""

    llm_timeout_seconds: int = 180
    """Timeout of one notebook model call."""

    max_notebooks: int = 50
    """Notebooks per student."""

    max_sources: int = 50
    """Sources per notebook."""

    source_max_chars: int = 600_000
    """Largest text of one source (characters)."""

    notebook_max_chars: int = 4_000_000
    """Largest total text of one notebook (characters)."""

    add_batch_max: int = 20
    """Sources one add request may carry."""

    max_artifacts: int = 60
    """Studio outputs kept per notebook."""

    chat_full_context_tokens: int = 80_000
    """Up to this many tokens the whole notebook goes to the chat model; above it,
    retrieval picks passages."""

    studio_context_tokens: int = 150_000
    """Token cap of the source pack for Studio outputs."""

    thin_sources_chars: int = Field(default=6_000, ge=0)
    """Below this many characters of ready source text (or with no source at all) a
    Studio request suggests searching the web for more sources. About one page."""

    multi_hop_enabled: bool = False
    """In retrieval mode a small model (AI task RETRIEVAL_PLAN) checks whether the
    found passages answer the question and searches again for what is missing."""

    multi_hop_max_hops: int = Field(default=2, ge=0, le=5)
    """Follow-up retrieval rounds at most (each one small-model call)."""

    multi_hop_queries_per_hop: int = Field(default=3, ge=1, le=3)
    """Follow-up queries of one round at most."""

    decompose_enabled: bool = False
    """A complex chat question (heuristic, then AI task QUERY_DECOMPOSE) is split
    into sub-questions; each gets its own retrieval and the main model synthesises
    from the shorter, focused pack."""

    decompose_max_parts: int = Field(default=4, ge=2, le=6)
    """Sub-questions of one question at most."""

    faithfulness_check: bool = False
    """A small model (AI task STUDIO_FAITHFULNESS) checks Studio outputs against
    their sources; a failure gets one regeneration, then the output is marked
    `verification: unverified` in its content."""

    assessment_pipeline: bool = True
    """Quizzes and flash cards are planned before they are written: source profile
    (AI task STUDIO_SOURCE_PROFILE), mode, blueprint (STUDIO_ASSESSMENT_PLAN),
    batches per blueprint slice and a solver check (STUDIO_ITEM_VERIFY). Off: one
    call as before."""

    assessment_batch_size: int = Field(default=8, ge=1, le=20)
    """Blueprint slots written by one model call."""

    assessment_fill_rounds: int = Field(default=2, ge=0, le=4)
    """Extra rounds that rewrite the slots whose items were rejected."""

    assessment_verify: bool = True
    """A cheap solver checks every item without the sources (STUDIO_ITEM_VERIFY)."""

    web_materials_enabled: bool = True
    """A web page added as a source is scanned for linked files and article images
    (PDF, DOCX, PPTX, XLSX, PNG, JPEG, WebP, audio); a cheap model (AI task
    WEB_MATERIAL_TRIAGE) keeps the substantive ones, which are stored in the owner's
    files and added to the same notebook, private to it."""

    web_materials_per_page: int = Field(default=10, ge=0, le=20)
    """Candidates one page may offer at most (0 switches gathering off)."""

    web_materials_max_bytes: int = Field(default=20_971_520, ge=1024)
    """Largest file gathered from a page; bigger ones are skipped."""

    web_materials_min_image_px: int = Field(default=200, ge=1)
    """Images with a declared width or height below this are icons, not material."""

    web_materials_timeout_seconds: float = Field(default=15.0, gt=0, le=120)
    """Download timeout of one gathered file."""

    slides_research_enabled: bool = True
    """A confirmed presentation plan is researched per slide and gets images."""

    slides_research_concurrency: int = Field(default=4, ge=1, le=16)
    """Slides researched at the same time (a bounded semaphore)."""

    slides_images_per_slide: int = Field(default=2, ge=0, le=5)
    """Image candidates looked up per slide (0 turns the images off)."""

    slides_image_max_bytes: int = Field(default=5_242_880, ge=1024)
    """Largest slide image; bigger ones are skipped."""

    slides_commons_enabled: bool = True
    """Look up licensed images on Wikimedia Commons (needs network access)."""


class VectorsSettings(BaseModel):
    """Embeddings and search by meaning.

    The model, vector size and batch size are the `EMBEDDING` AI task (`AI__TASKS__
    EMBEDDING__*`); `FEATURES__VECTOR_SEARCH` switches the whole thing.
    """

    query_timeout_seconds: float = 2.5
    """How long a chat turn waits for the vector of the question; later it searches
    by words only."""

    query_cache_seconds: int = 86_400
    """How long the vector of a question is kept in Redis (same text, same vector)."""

    daily_token_budget: int = 20_000_000
    """Tokens the embedding jobs may spend per day, all together (20 million is about
    USD 0.40 with the default model); the rest waits for tomorrow. 0 means no limit."""

    backfill_texts_per_run: int = 256
    """Distinct passages one `notebooks.embed_passages` run embeds at most (the job
    runs every 10 minutes until every passage has its vector)."""


class KnowledgeSettings(BaseModel):
    """Knowledge base: hybrid search thresholds (vector, trigram and full text)."""

    vector_min_similarity: float = Field(default=0.45, ge=0, le=1)
    """Smallest cosine similarity for a vector hit to count."""

    trigram_min_similarity: float = Field(default=0.2, ge=0, le=1)
    """Smallest pg_trgm similarity (key, title or value) for a partial-match hit."""

    candidates: int = Field(default=20, ge=1, le=200)
    """Hits each signal (vector, words) contributes before reciprocal rank fusion."""

    default_limit: int = Field(default=5, ge=1, le=50)
    """Hits `KnowledgeSearchPort.search` returns when the caller gives no limit."""


DEV_ACTIVITIES_SECRET = "dev-activities-secret-change-me"
DEV_ACTIVITIES_IP_SALT = "dev-activities-ip-salt-change-me"


class ActivitiesSettings(BaseModel):
    """Clubs, events and opportunities: signing secret and IP hashing salt."""

    secret: SecretStr = SecretStr(DEV_ACTIVITIES_SECRET)
    """Signs public club links and tokens. Left at the dev value, it is derived from the
    service token, so production never signs with a published constant."""

    ip_salt: SecretStr = SecretStr(DEV_ACTIVITIES_IP_SALT)
    """Salt hashing visitor IPs for club analytics (derived like the secret)."""

    turnstile_mode: Literal["real", "fake"] = "fake"
    """`real` verifies the public club contact form with Cloudflare Turnstile; `fake`
    accepts any non-blank token (dev and tests)."""

    turnstile_site_key: str = ""
    """Public Turnstile site key the form widget uses (shown to visitors)."""

    turnstile_secret: SecretStr = SecretStr("")
    """Turnstile secret key; required when `TURNSTILE_MODE=real`."""

    turnstile_verify_url: str = (
        "https://challenges.cloudflare.com/turnstile/v0/siteverify"
    )
    """Turnstile siteverify endpoint."""

    media_max_photo_bytes: int = Field(default=15 * 1024 * 1024, gt=0)
    """Largest club photo upload (15 MiB); an admin may override it per club."""

    media_max_video_bytes: int = Field(default=300 * 1024 * 1024, gt=0)
    """Largest club video upload (300 MiB); an admin may override it per club."""

    media_club_quota_bytes: int = Field(default=5 * 1024 * 1024 * 1024, gt=0)
    """Storage one club's media may use in total (5 GiB); overridable per club."""


class IdentitySettings(BaseModel):
    """Identity module: account lifecycle."""

    account_deletion_days: int = Field(default=30, ge=1, le=365)
    """Days a deleted account stays restorable (by logging in) before the purge."""

    remember_days: int = Field(default=365, ge=1, le=3650)
    """Days a remembered device stays signed in to IHT ID (Hydra ``remember_for``)."""

    mcp_extra_redirect_uris: list[str] = Field(default_factory=list)
    """Exact redirect URIs MCP clients may self-register, beside the known services."""


class FilesSettings(BaseModel):
    """Files module: limits of single purposes."""

    lms_video_max_mb: int = Field(default=500, ge=1)
    """Largest lesson video uploaded to an LMS video block, in MiB (default 500)."""


class LmsSettings(BaseModel):
    """LMS module: limits of server-side code grading."""

    code_grade_per_minute: int = Field(default=10, ge=1)
    """Server grades of code blocks one learner may request per minute."""

    code_guest_grade_per_minute: int = Field(default=10, ge=1)
    """Guest code grades in public courses per client address per minute."""

    code_guest_grade_course_per_minute: int = Field(default=60, ge=1)
    """Guest code grades in one public course per minute, from all addresses."""

    code_grade_concurrency: int = Field(default=2, ge=1, le=64)
    """Grades (disposable grading workers) running at once in one API process."""

    code_grade_queue_seconds: float = Field(default=5.0, ge=0, le=60)
    """Seconds a grade waits for a free slot before the API answers 503."""

    code_grade_idempotency_seconds: int = Field(default=600, ge=10)
    """Seconds a grade result is kept for a retry with the same Idempotency-Key."""


class RatingSettings(BaseModel):
    """Weights of the overall student rating (`IHSP_RATING__*`).

    The defaults equal `RatingWeights` in
    `app/modules/academic/domain/marks/overall_rating.py`.
    """

    base: float = 100.0
    """Score every student starts the academic year with."""

    category_points: dict[str, float] = Field(
        default_factory=lambda: {
            "olympiad": 10.0,
            "award": 8.0,
            "scholarship": 8.0,
            "research": 8.0,
            "academic": 6.0,
            "leadership": 5.0,
            "arts": 5.0,
            "sports": 5.0,
            "other": 3.0,
        }
    )
    """Points of a certificate by honor category (JSON object)."""

    level_points: dict[str, float] = Field(
        default_factory=lambda: {
            "school": 0.0,
            "regional": 3.0,
            "national": 6.0,
            "international": 10.0,
        }
    )
    """Extra points of a certificate by level (JSON object)."""

    marks_threshold: float = 3.0
    """Lesson-mark average above which the marks bonus starts."""

    marks_points: float = Field(default=20.0, ge=0)
    """Bonus per mark point of the average above the threshold."""

    absence_points: float = Field(default=1.0, ge=0)
    """Points taken per missed lesson (platform and EMIS counted once)."""

    work_off_points: float = Field(default=2.0, ge=0)
    """Points taken per work-off."""


class FacesSettings(BaseModel):
    """Face recognition at the entrance (module faces)."""

    mode: Literal["fake", "opencv"] = "fake"
    """`fake` hashes the image (tests, development); `opencv` runs YuNet and SFace."""

    model_dir: str = "/opt/face-models"
    """Folder with the YuNet and SFace ONNX files (scripts/download_face_models.sh)."""

    match_threshold: float = 0.363
    """Cosine similarity at or above which two faces are one person (SFace default)."""

    device_rate_per_minute: int = 60
    """Most identify requests per minute of one entrance device."""


class LibrarySettings(BaseModel):
    """The library (`lib.ihsu.uz`): sizes, quotas, limits and UniLibrary.

    UniLibrary is a switched-off base: it stays off until Administration enables it.
    """

    file_max_bytes: int = 314_572_800
    """Largest file of a book (default 300 MiB)."""

    material_student_max_bytes: int = 20_971_520
    """Largest file of a student's material (default 20 MiB)."""

    material_student_max_pages: int = 60
    """Most pages in a student's material."""

    material_teacher_max_bytes: int = 104_857_600
    """Largest file of a teacher's material (default 100 MiB)."""

    student_quota_bytes: int = 314_572_800
    """Library storage of one student (default 300 MiB), apart from the file quota."""

    teacher_quota_bytes: int = 2_147_483_648
    """Library storage of one teacher (default 2 GiB)."""

    reader_url_seconds: int = 900
    """How long a signed reader URL of a book file lives."""

    teacher_review: bool = False
    """True sends teachers' materials through the librarian queue too; false
    publishes them at once."""

    list_max_items: int = 100
    """Most items in one reading list."""

    limit_uploads_day_student: int = 10
    """Materials a student may upload per day."""

    limit_uploads_week_student: int = 40
    """Materials a student may upload per week."""

    limit_uploads_day_teacher: int = 30
    """Materials a teacher may upload per day."""

    limit_reports_day: int = 10
    """Reports one person may file per day."""

    auto_hold_reporters: int = 2
    """Different reporters that hide an item until a librarian decides."""

    queue_sla_school_days: int = 2
    """School days a librarian has to decide before the queue reminder fires."""

    offline_max_items: int = 5
    """Items one person may keep for offline reading (shown to the app)."""

    offline_max_bytes: int = 419_430_400
    """Bytes of offline items per person (default 400 MiB, shown to the app)."""

    unilibrary_enabled: bool = False
    """UniLibrary (unilibrary.uz) link-only cards. Off until Administration agrees."""

    unilibrary_anonymous_cards: bool = False
    """True shows UniLibrary cards to visitors who are not signed in."""

    unilibrary_base_url: str = "https://api.unilibrary.uz"
    """Base URL of the UniLibrary API."""

    unilibrary_rps: float = 3.0
    """Requests per second sent to UniLibrary, all users together."""

    unilibrary_concurrency: int = 2
    """UniLibrary requests in flight at once."""

    unilibrary_list_timeout: float = 8.0
    """Seconds to wait for a UniLibrary list or search answer."""

    unilibrary_detail_timeout: float = 5.0
    """Seconds to wait for a UniLibrary record."""

    unilibrary_cache_list_ttl: int = 600
    """Seconds a UniLibrary list or search answer is cached."""

    unilibrary_cache_detail_ttl: int = 86_400
    """Seconds a UniLibrary record is cached."""

    unilibrary_stale_ttl: int = 604_800
    """Seconds an expired answer may still be served while UniLibrary is down."""

    unilibrary_breaker_failures: int = 3
    """Failures in a row that open the UniLibrary circuit breaker."""

    unilibrary_breaker_seconds: int = 60
    """Seconds the circuit breaker stays open."""

    unilibrary_user_agent: str = "IHSP-library/1.0 (+https://ihsu.uz)"
    """User-Agent of UniLibrary requests: we say who we are and never pose as a
    browser."""

    unilibrary_contact: str = ""
    """E-mail or URL where UniLibrary can reach us; added to the User-Agent."""

    unilibrary_user_searches_per_min: int = 30
    """UniLibrary searches one person may start per minute."""

    unilibrary_description_max: int = 600
    """Characters of a UniLibrary description kept in a card."""

    public_base_url: str = "https://lib.ihsu.uz"
    """Public origin of the library; links in notifications and pages start with it."""

    taxonomy_cache_ttl: int = 604_800
    """Seconds the subject and topic lists are cached."""

    def unilibrary_agent(self) -> str:
        """The User-Agent header: the configured one plus the contact, if any."""
        if not self.unilibrary_contact:
            return self.unilibrary_user_agent
        contact = f"contact: {self.unilibrary_contact}"
        agent = self.unilibrary_user_agent
        if agent.endswith(")"):
            return f"{agent[:-1]}; {contact})"
        return f"{agent} ({contact})"


PUSH_ENDPOINT_SUFFIXES = (
    "googleapis.com",  # FCM: Chrome, Edge-on-Android, Brave, Opera, Samsung Internet
    "push.apple.com",  # APNs web push: Safari and installed iOS apps
    "mozilla.com",  # Firefox (updates.push.services.mozilla.com)
    "notify.windows.com",  # WNS: Edge on Windows
)


class PushSettings(BaseModel):
    """Web Push (VAPID): a second notification channel next to Telegram.

    Generate a key pair with `uv run python scripts/gen_vapid.py`. The private key
    stays in the environment; only the public key is served to browsers.
    """

    enabled: bool = False
    """Turn Web Push on (needs the VAPID keys); also needs FEATURES__PUSH."""

    vapid_public_key: str | None = None  # base64url, uncompressed P-256 point
    vapid_private_key: SecretStr | None = None  # base64url, 32-byte scalar
    subject: str = (
        "mailto:admin@ihsu.uz"  # contact for push services (mailto: or https:)
    )
    per_second: int = Field(default=50, ge=1)
    """Pushes sent per second."""

    timeout_seconds: float = Field(default=10, gt=0)
    """Timeout of one push request."""

    ttl_seconds: int = Field(default=86400, ge=0)
    """How long a push service keeps an undelivered message."""

    # A subscription endpoint is a URL the server calls, so only the known push
    # services are accepted (host equals the suffix or ends with `.suffix`).
    endpoint_suffixes: tuple[str, ...] = PUSH_ENDPOINT_SUFFIXES

    @field_validator("vapid_public_key", "vapid_private_key", mode="before")
    @classmethod
    def _empty_is_none(cls, value: object) -> object:
        return None if value == "" else value

    @model_validator(mode="after")
    def _enabled_needs_keys(self) -> "PushSettings":
        if not self.enabled:
            return self
        if not (self.vapid_public_key and self.vapid_private_key):
            raise ValueError(
                "PUSH__ENABLED needs PUSH__VAPID_PUBLIC_KEY and _PRIVATE_KEY"
            )
        if not self.subject.startswith(("mailto:", "https://")):
            raise ValueError("PUSH__SUBJECT must start with mailto: or https://")
        return self


class SmtpOutSettings(BaseModel):
    """Outbound SMTP relay (Mailpit in dev)."""

    host: str = "localhost"
    """Outbound SMTP relay host."""

    port: int = 1025
    """Outbound SMTP port."""

    username: str | None = None
    """Relay login; empty for none."""

    password: SecretStr | None = None
    """Relay password; empty for none."""

    starttls: bool = False
    """Use STARTTLS with the relay."""

    mail_domain: str = "mail.ihsu.uz"
    """Domain of the students' mailboxes (`<login>@<domain>`)."""

    system_from: str = "no-reply@ihsu.uz"
    """Sender of system emails (activation, reset)."""


class MailOutboundSettings(BaseModel):
    """People-to-people email sent from the platform (compose dialog)."""

    enabled: bool = False
    """Allow students and staff to send email from the platform."""

    host: str = "localhost"
    """SMTP host (Mailpit in development)."""

    port: int = 1025
    """SMTP port."""

    user: str | None = None
    """SMTP login; empty for none."""

    password: SecretStr | None = None
    """SMTP password; empty for none."""

    from_address: str = "no-reply@ihsu.uz"
    """Envelope and header sender; the user's name is shown as the display name."""

    starttls: bool = False
    """Use STARTTLS (port 465 uses implicit TLS)."""

    per_user_per_day: int = 20
    """Emails one user may send per day."""

    max_recipients: int = 5
    """Recipients in one email."""


class MailSettings(BaseModel):
    """Settings of the mail module that are not the mailbox relay."""

    outbound: MailOutboundSettings = Field(default_factory=MailOutboundSettings)


class SmtpInSettings(BaseModel):
    """Inbound SMTP server."""

    host: str = "0.0.0.0"  # nosec B104 -- listens in a container; nginx is the boundary
    """Address the inbound SMTP server listens on (all interfaces)."""

    port: int = 2525
    """Inbound SMTP port."""

    tls_cert_path: str | None = None
    """TLS certificate for STARTTLS; empty disables it."""

    tls_key_path: str | None = None
    """TLS private key for STARTTLS."""

    max_bytes: int = 26214400
    """Largest accepted message (bytes)."""

    check_spf: bool = False  # dev
    """Run SPF checks on inbound mail (off in dev)."""

    check_dkim: bool = False  # dev
    """Run DKIM checks on inbound mail (off in dev)."""


class BugsinkSettings(BaseModel):
    """Error tracking (`IHSP_BUGSINK__...`): Sentry DSN of the Bugsink server.

    Empty DSN means off. Events carry no personal data and no auth headers or cookies.
    """

    dsn: str = ""
    """Bugsink project DSN (https://<key>@host/<project>). Empty = off."""

    release: str = ""
    """Release sent with events; the image version (set by the build)."""

    traces_sample_rate: float = 0.0
    """Performance tracing sample rate; 0 keeps it off."""

    api_url: str = ""
    """Base URL of the Bugsink server for its REST API (the admin page). Empty = off."""

    api_token: SecretStr = SecretStr("")
    """Bugsink API token for the admin page (secret).

    Empty means off.
    """

    projects: list[str] = Field(default_factory=list)
    """Bugsink project ids offered as the logs filter.

    One id per list item.
    """


class UrlsSettings(BaseModel):
    """Public origins of the apps and services."""

    id: str = "http://localhost:3001"
    """Origin of the sign-in app."""

    sp: str = "http://localhost:3002"
    """Origin of the student app."""

    staff: str = "http://localhost:3003"
    """Origin of the teacher app."""

    admin: str = "http://localhost:3004"
    """Origin of the admin app."""

    lms: str = "http://localhost:3005"
    """Origin of the LMS app."""

    share: str = "http://localhost:3006"  # static share app origin
    """Origin of the static share app."""

    app: str = "http://localhost:3007"  # installable PWA, a second `next dev -p 3007`
    """Origin of the installable app (PWA), a second build of the student app."""

    library: str = "http://localhost:3008"
    """Origin of the library app (prod https://lib.ihsu.uz)."""

    admission: str = "http://localhost:3009"
    """Origin of the admission app (prod https://admission.ihsu.uz)."""

    short_links: str = "http://localhost:8000/s"  # prod https://s.ihsu.uz
    """Base of short links (production: its own host)."""

    rooms: str = "http://localhost:8000/r"  # prod https://ihsu.uz/r
    """Base of room links."""

    api: str = "http://localhost:8000"
    """Origin of the API."""

    mcp: str = "http://localhost:8000/mcp"
    """Base URL of the MCP servers."""


class McpSettings(BaseModel):
    """The MCP servers: how long traces are kept, how often a sync may be asked."""

    call_log_retention_days: int = Field(default=90, ge=1)
    """Days a row of the MCP call log is kept."""

    sync_cooldown_seconds: int = Field(default=1800, ge=60)
    """Seconds between self-service EMIS syncs of one student through MCP."""

    upload_hosts: str = "files.oaiusercontent.com,*.oaiusercontent.com"
    """Comma list of host names `upload_file` may download from (a ChatGPT file
    parameter's download_url). `*.example.com` matches sub-domains. https only; the
    host must also resolve to public addresses only."""


class GithubSettings(BaseModel):
    """Public GitHub reading (`IHSP_GITHUB__...`): the external source reader."""

    token: SecretStr | None = None
    """Optional read-only token, sent only in the `Authorization` header to
    api.github.com to raise the rate limit; never logged. Empty: anonymous."""


class GoogleSettings(BaseModel):
    """Google Drive public links (`IHSP_GOOGLE__...`): the external source reader."""

    drive_api_key: SecretStr | None = None
    """Optional Drive API key (www.googleapis.com) for listing public folders;
    never logged. Empty: single files and Docs still work, folders do not."""


class MigrationSettings(BaseModel):
    """Server-to-server migration: the directory shared with the host runner."""

    dir: str = ""
    """Directory (prod: ``/migration``, a bind mount of ``data/migration``) where the
    API queues requests for ``scripts/migrate_runner.sh`` and reads its reports. Empty:
    the feature is off."""


class HttpSettings(BaseModel):
    """HTTP edge: which proxy may pass on the real client address."""

    trusted_proxies: str = ""
    """Comma list of IPs and CIDR networks of the reverse proxy whose X-Forwarded-For
    is believed (prod: the edge nginx). Empty: no proxy, the TCP peer is the client.
    Wildcards are refused."""

    @field_validator("trusted_proxies")
    @classmethod
    def _well_formed(cls, value: str) -> str:
        parse_trusted_proxies(value)  # raises ValueError on anything but IPs and CIDRs
        return value

    @property
    def trusted_networks(self) -> tuple[IPNetwork, ...]:
        """The parsed networks of ``trusted_proxies``."""
        return parse_trusted_proxies(self.trusted_proxies)


class AppSettings(BaseModel):
    """Release numbers of the installed app, served by GET /v1/app/version.

    Versions are dotted non-negative integers ("1", "1.4", "1.4.2"). The app asks
    for them on start: older than `latest` offers an update, older than
    `min_supported` forces it.
    """

    latest: str = "1.0.0"
    """Newest released version of the installed app."""

    min_supported: str = "1.0.0"
    """Oldest version that may still run; older ones are forced to update."""

    @field_validator("latest", "min_supported")
    @classmethod
    def _dotted_integers(cls, value: str) -> str:
        parse_version(value)
        return value

    @model_validator(mode="after")
    def _min_supported_not_above_latest(self) -> "AppSettings":
        if compare_versions(self.min_supported, self.latest) > 0:
            raise ValueError(
                f"min_supported {self.min_supported} is above latest {self.latest}"
            )
        return self


class LimitsSettings(BaseModel):
    """Quotas and rate limits, per role where the name says so.

    `*_student` and `*_admin` limits belong to that role's users (an admin uses the
    Administration assistant, a student the student one); the rest apply to everyone.
    """

    storage_student_bytes: int = 1610612736
    """File storage quota of a student (default 1.5 GiB)."""

    storage_staff_bytes: int = 10737418240
    """File storage quota of a teacher or admin (default 10 GiB)."""

    file_max_bytes: int = 104857600
    """Largest single upload (default 100 MiB)."""

    ai_text_max_bytes: int = 8_000_000
    """Largest file text the assistant reads page by page (default 8 MB, the 1000
    pages of 8 KB that read_file can address); bigger texts are refused."""

    ai_session_hours: int = 5
    """Length of an assistant budget window; a new one starts at the next message."""

    ai_session_tokens_student: int = 200000
    """Student assistant tokens per session window (times the task's budget_weight).
    -1 means no cap."""

    ai_daily_tokens_student: int = 600000
    """Student assistant tokens per day (Tashkent date). -1 means no cap."""

    ai_smart_requests_per_week_student: int = Field(default=3, ge=-1)
    """Smart-tier messages a student may send per week (Monday to Monday, Tashkent).
    0 switches the smart tier off for students; -1 means no cap. A soft default: admins
    can change it at runtime and per user. Staff are not limited."""

    ai_lms_tutor_per_day_student: int = Field(default=30, ge=-1)
    """Questions a student may ask the lesson tutor per day (Tashkent date), all
    steps together. 0 turns the tutor off for students; -1 means no cap. Staff are
    not limited."""

    ai_max_tool_steps: int = 8
    """Most model requests (tool rounds) in one assistant turn."""

    ai_chat_history_limit: int = Field(default=20, ge=2, le=200)
    """Latest chat messages sent to the model with each question (assistant and
    notebook chats); the model reads older ones with `read_chat_history`. The
    environment default is `AI__CHAT_HISTORY_LIMIT`."""

    ai_ask_before_web_search: int = Field(default=1, ge=0, le=1)
    """1: when the school data has nothing, the student assistant asks before it
    searches the internet (the search is an approval card); 0: it searches at once.
    The environment default is `AI__ASK_BEFORE_WEB_SEARCH`."""

    ai_smart_weight: int | None = Field(default=None, ge=1)
    """Deprecated: use `AI__TASKS__STUDENT_CHAT_SMART__BUDGET_WEIGHT` (default 8)."""

    mail_per_day: int = 20
    """Messages a student may send per day."""

    mail_recipients: int = 5
    """Recipients allowed in one message."""

    mail_global_per_day: int = 2000
    """Messages the whole system may send per day."""

    otp_codes_per_hour: int = 5
    """One-time codes sent to one account per hour."""

    otp_failures_per_day: int = 10
    """Wrong one-time code attempts allowed per account per day."""

    room_pin_attempts: int = 5
    """Room PIN attempts; reserved, nothing reads it yet."""

    attendance_edit_days: int = 7
    """Days after a lesson during which its attendance can still be edited."""

    nb_session_tokens_student: int = 1_500_000
    """Notebook weighted tokens per session (input + 0.1 x cached + 5 x output).
    -1 means no cap."""

    nb_daily_tokens_student: int = 4_000_000
    """Notebook weighted tokens per day. -1 means no cap."""

    nb_artifacts_per_day: int = 20
    """Studio outputs a student may start per day. -1 means no cap."""

    nb_audio_per_day: int = 0
    """Audio overviews per day; 0 switches the counter off (the kind is not built)."""

    media_jobs_per_week: int = 10
    """Videos and voice-overs a teacher may start per week. -1 means no cap."""

    nb_slides_per_day: int = 6
    """Slide decks per day (also counts toward nb_artifacts_per_day).
    -1 means no cap."""

    nb_infographics_per_day: int = 6
    """Infographics per day (also counts toward nb_artifacts_per_day).
    -1 means no cap."""

    nb_concurrent_artifacts: int = 3
    """Studio outputs one student may have generating at the same time."""

    nb_chat_per_minute: int = 10
    """Notebook chat messages per minute."""

    nb_source_adds_per_hour: int = 60
    """Sources a student may add per hour."""

    nb_search_per_minute: int = Field(default=30, ge=1)
    """Full-text searches in the sources of notebooks per minute of one user."""

    nb_web_materials_per_day: int = Field(default=30, ge=-1)
    """Files gathered from web pages into a student's notebooks per day (Tashkent
    date). 0 switches gathering off; -1 means no cap."""

    nb_media_described_per_day: int = Field(default=20, ge=-1)
    """Images described and audio transcribed by the media model (AI task
    MEDIA_DESCRIBE) per student and day. -1 means no cap."""

    admit_item_review_per_day: int = Field(default=60, ge=-1)
    """Admission app: item reviews a student may ask a day; -1 is no cap."""

    admit_essay_review_per_week: int = Field(default=10, ge=-1)
    """Admission app: base essay reviews (one per request that runs the model) per
    week. -1 means no cap."""

    admit_essay_uni_review_per_week: int = Field(default=30, ge=-1)
    """Admission app: per-university essay reviews (one per university the model
    reviews) per week. -1 means no cap."""

    admit_essay_studio_runs_per_day: int = Field(default=30, ge=-1)
    """Admission app, prompt studio: sample runs (one per essay sample, each runs
    the model twice) per staff member and day. The value is the same for every
    staff member (staff are not unlimited here); -1 means no cap."""

    admit_alignment_map_per_week: int = Field(default=5, ge=-1)
    """Admission app: Alignment maps per week. -1 means no cap."""

    admit_research_per_day: int = Field(default=3, ge=-1)
    """Admission app: Institution research runs per day. -1 means no cap."""

    admit_proof_check_per_day: int = Field(default=10, ge=-1)
    """Admission app: Proof checks per day. -1 means no cap."""

    admit_goal_plan_per_week: int = Field(default=5, ge=-1)
    """Admission app: Goal plans per week. -1 means no cap."""

    admit_opportunity_plan_per_week: int = Field(default=3, ge=-1)
    """Admission app: AI opportunity plans per week. -1 means no cap."""

    admit_essay_coach_per_day: int = Field(default=30, ge=-1)
    """Admission app: essay coach requests per day. -1 means no cap."""

    admit_career_ai_per_week: int = Field(default=10, ge=-1)
    """Admission app: career suggestions (professions, majors, spike) per week. -1
    means no cap."""

    admit_list_suggest_per_week: int = Field(default=5, ge=-1)
    """Admission app: AI suggestions for the university list per week. -1 means no
    cap."""

    admit_project_ideas_per_week: int = Field(default=5, ge=-1)
    """Admission app: AI project-idea generations per week. -1 means no cap."""

    admit_tasks_suggest_per_week: int = Field(default=5, ge=-1)
    """Admission app: AI task suggestions per week. -1 means no cap."""

    admit_assistant_per_day: int = Field(default=40, ge=-1)
    """Admission app: assistant messages per day. -1 means no cap."""

    admit_voice_per_day: int = Field(default=40, ge=-1)
    """Admission app: voice transcriptions and read-aloud requests per day. -1 means
    no cap."""

    admit_voice_max_bytes: int = Field(default=3_145_728, ge=16_384, le=20_971_520)
    """Admission app: the largest voice recording accepted (bytes, never stored)."""

    admit_upload_max_bytes: int = Field(
        default=26_214_400, ge=1_048_576, le=104_857_600
    )
    """Admission app: the largest document upload accepted (bytes; PDF, JPEG or PNG,
    stored without a virus scan)."""

    admit_voice_max_seconds: int = Field(default=120, ge=5, le=600)
    """Admission app: the longest voice recording accepted (seconds)."""

    admit_speech_max_chars: int = Field(default=600, ge=20, le=4000)
    """Admission app: the longest text read aloud in one request (characters)."""

    admit_app_review_per_week: int = Field(default=3, ge=-1)
    """Admission app: Full application reviews per week. -1 means no cap."""

    web_search_per_day_student: int = Field(default=10, ge=-1)
    """Web searches a student may start per day (Tashkent date): a chat message with the
    web toggle on counts one, a Discover `fast` search one, a `deep` one
    `web_search_deep_queries`. 0 forbids web search; -1 means no cap."""

    web_search_per_day_staff: int = Field(default=30, ge=0)
    """Web searches per day of a teacher, administrator or other non-student."""

    web_search_max_results: int = Field(default=5, ge=1, le=10)
    """Results of one search for a chat answer."""

    web_search_discover_results: int = Field(default=8, ge=1, le=20)
    """Results of one search for Discover (`fast` shows them all)."""

    web_search_deep_queries: int = Field(default=3, ge=1, le=5)
    """Searches a Discover `deep` run makes, also what it costs from the daily quota."""

    web_search_deep_results: int = Field(default=12, ge=1, le=25)
    """Results a Discover `deep` run keeps after ranking its searches."""

    web_search_local_min_new: int = Field(default=4, ge=0, le=20)
    """New stored pages (not already in the notebook or chat) that answer a search.

    At least this many: Exa is not called and the daily quota is not spent. 0 means
    always ask Exa."""

    lms_ai_session_tokens: int = 1_500_000
    """Course workspace tokens per session window of one staff member (the author
    assistant counts model tokens times the task's budget weight; notebook chat and
    Studio in a workspace count weighted tokens like notebooks do)."""

    lms_ai_daily_tokens: int = 4_000_000
    """Course workspace tokens per day (Tashkent date) of one staff member."""

    lms_ai_artifacts_per_day: int = 30
    """Studio outputs one staff member may start per day in course workspaces."""

    lms_ai_chat_per_minute: int = 12
    """Author assistant and workspace chat messages per minute of one staff member."""

    lms_ai_max_tool_steps: int = 12
    """Most model requests (tool rounds) in one author assistant turn."""


class DocsSettings(BaseModel):
    """Links to the public documentation site, shown by the web apps."""

    personal_tokens_url: str | None = (
        "https://interhousedev.github.io/ihsp-backend/personal-tokens/"
    )
    """Guide to personal access tokens (`IHSP_DOCS__PERSONAL_TOKENS_URL`)."""

    entrance_devices_url: str | None = (
        "https://interhousedev.github.io/ihsp-backend/entrance-devices/"
    )
    """Guide to entrance devices (`IHSP_DOCS__ENTRANCE_DEVICES_URL`)."""


class AppleWalletSettings(BaseModel):
    """Apple Wallet passes of the student card; disabled until every value is set."""

    pass_type_id: str = ""
    """Pass Type ID registered at Apple, e.g. `pass.uz.example.card`."""

    team_id: str = ""
    """Apple Developer team id."""

    cert_path: str = ""
    """Pass Type ID certificate file (PEM or DER)."""

    key_path: str = ""
    """Private key of the certificate (PEM)."""

    key_password: SecretStr | None = None
    """Password of the private key, if it has one."""

    wwdr_path: str = ""
    """Apple WWDR intermediate certificate (PEM or DER)."""

    @property
    def enabled(self) -> bool:
        """Whether every required value is set."""
        return all(
            (
                self.pass_type_id,
                self.team_id,
                self.cert_path,
                self.key_path,
                self.wwdr_path,
            )
        )


class GoogleWalletSettings(BaseModel):
    """Google Wallet passes of the student card; disabled until configured."""

    issuer_id: str = ""
    """Issuer id from the Google Pay & Wallet Console."""

    service_account_path: str = ""
    """Service-account JSON key file that signs the save links."""

    class_suffix: str = "student_card"
    """Suffix of the generic pass class id (`<issuer_id>.<suffix>`)."""

    @property
    def enabled(self) -> bool:
        """Whether the issuer and the key file are set."""
        return bool(self.issuer_id and self.service_account_path)


class WalletSettings(BaseModel):
    """Wallet passes of the student card."""

    apple: AppleWalletSettings = Field(default_factory=AppleWalletSettings)
    google: GoogleWalletSettings = Field(default_factory=GoogleWalletSettings)


class Settings(BaseSettings):
    """All settings of one process; development defaults match materials/dev.env."""

    model_config = SettingsConfigDict(
        env_prefix="IHSP_",
        env_nested_delimiter="__",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        env_ignore_empty=True,  # `IHSP_X=` in a file means "not set"
    )

    env: Literal["dev", "test", "prod"] = "dev"
    """Environment: `dev`, `test` or `prod`. `prod` refuses the development secrets."""

    log_level: str = "INFO"
    """Log level of every process (DEBUG, INFO, WARNING or ERROR)."""

    public_app_name: str = DEFAULT_APP_NAME
    """Product name shown in emails, Telegram messages, AI prompts and display names."""

    brand: BrandSettings = Field(default_factory=BrandSettings)

    database: DatabaseSettings = Field(default_factory=DatabaseSettings)
    redis: RedisSettings = Field(default_factory=RedisSettings)
    s3: S3Settings = Field(default_factory=S3Settings)
    vault: VaultSettings = Field(default_factory=VaultSettings)
    bot_vault: BotVaultSettings = Field(default_factory=BotVaultSettings)
    essay_vault: EssayVaultSettings = Field(default_factory=EssayVaultSettings)
    ai_connector_vault: AiConnectorVaultSettings = Field(
        default_factory=AiConnectorVaultSettings
    )
    hydra: HydraSettings = Field(default_factory=HydraSettings)
    jwt_bearer: JwtBearerSettings = Field(default_factory=JwtBearerSettings)
    tokens: TokensSettings = Field(default_factory=TokensSettings)
    telegram: TelegramSettings = Field(default_factory=TelegramSettings)
    bot: BotSettings = Field(default_factory=BotSettings)
    emis: EmisSettings = Field(default_factory=EmisSettings)
    openrouter: OpenRouterSettings = Field(default_factory=OpenRouterSettings)
    anthropic: AnthropicSettings = Field(default_factory=AnthropicSettings)
    exa: ExaSettings = Field(default_factory=ExaSettings)
    parallel: ParallelSettings = Field(default_factory=ParallelSettings)
    notebooks: NotebooksSettings = Field(default_factory=NotebooksSettings)
    vectors: VectorsSettings = Field(default_factory=VectorsSettings)
    knowledge: KnowledgeSettings = Field(default_factory=KnowledgeSettings)
    identity: IdentitySettings = Field(default_factory=IdentitySettings)
    activities: ActivitiesSettings = Field(default_factory=ActivitiesSettings)
    files: FilesSettings = Field(default_factory=FilesSettings)
    lms: LmsSettings = Field(default_factory=LmsSettings)
    rating: RatingSettings = Field(default_factory=RatingSettings)
    library: LibrarySettings = Field(default_factory=LibrarySettings)
    faces: FacesSettings = Field(default_factory=FacesSettings)
    push: PushSettings = Field(default_factory=PushSettings)
    smtp_out: SmtpOutSettings = Field(default_factory=SmtpOutSettings)
    mail: MailSettings = Field(default_factory=MailSettings)
    smtp_in: SmtpInSettings = Field(default_factory=SmtpInSettings)
    http: HttpSettings = Field(default_factory=HttpSettings)
    migration: MigrationSettings = Field(default_factory=MigrationSettings)
    wallet: WalletSettings = Field(default_factory=WalletSettings)
    urls: UrlsSettings = Field(default_factory=UrlsSettings)
    mcp: McpSettings = Field(default_factory=McpSettings)
    github: GithubSettings = Field(default_factory=GithubSettings)
    google: GoogleSettings = Field(default_factory=GoogleSettings)
    bugsink: BugsinkSettings = Field(default_factory=BugsinkSettings)
    app: AppSettings = Field(default_factory=AppSettings)
    limits: LimitsSettings = Field(default_factory=LimitsSettings)
    ai: AiSettings = Field(default_factory=AiSettings)
    features: FeaturesSettings = Field(default_factory=FeaturesSettings)
    docs: DocsSettings = Field(default_factory=DocsSettings)
    web_search: WebSearchSettings = Field(default_factory=WebSearchSettings)
    admission: AdmissionSettings = Field(default_factory=AdmissionSettings)

    @model_validator(mode="after")
    def _fold_deprecated_variables(self) -> "Settings":
        """Move the old `OPENROUTER__MODEL_*` style variables onto the AI tasks."""
        fold_deprecated(self)
        return self

    def ai_profile(self, task: AiTask) -> ModelProfile:
        """The model, temperature, limits and routing a task runs with."""
        return self.ai.profile(task)

    @model_validator(mode="after")
    def _production_guard(self) -> "Settings":
        """Refuse development defaults that every process would share in production."""
        if self.env != "prod":
            return self
        for vault in (
            self.vault,
            self.bot_vault,
            self.essay_vault,
            self.ai_connector_vault,
        ):
            self._drop_dev_vault_token(vault)
        if self.telegram.bot_token.get_secret_value() == DEV_BOT_TOKEN:
            # An unset or empty env token arrives as the dev default; in production
            # that means "use the default bot's token from Vault".
            self.telegram.bot_token = SecretStr("")
        problems = _production_problems(self)
        if problems:
            raise ValueError("production settings missing: " + ", ".join(problems))
        return self

    @staticmethod
    def _drop_dev_vault_token(vault: VaultSettings) -> None:
        """Drop the dev token: AppRole replaces it and production never uses it."""
        if vault.role_id and vault.secret_id:
            vault.token = None
        elif vault.token is not None and vault.token.get_secret_value() == (
            DEV_VAULT_TOKEN
        ):
            vault.token = None

    def require_production_ready(self, process: str) -> None:
        """Check what only some processes need: AppRole, JWT key, AI keys, webhook.

        Called once at process start (`python -m app <process>`). Only the identity and
        worker processes (and the commands that run in their environment) read EMIS
        secrets or sign assertions, and api and worker need the OpenRouter and Exa keys
        (the bot holds them too but starts without: its AI calls fail when reached).
        """
        if self.env != "prod":
            return
        problems = self._missing_for(process)
        if problems:
            raise ValueError(
                f"production settings missing for {process}: " + ", ".join(problems)
            )

    def _missing_for(self, process: str) -> list[str]:
        """Names of the settings `process` still lacks in production."""
        problems = []
        if process in SECRET_HOLDING_PROCESSES:
            if not (self.vault.role_id and self.vault.secret_id):
                problems.append("VAULT__ROLE_ID and VAULT__SECRET_ID")
            if self.jwt_bearer.ephemeral:
                problems.append("JWT_BEARER__PRIVATE_KEY_PEM or _PATH")
        if process in AI_KEY_PROCESSES:
            if self.openrouter.api_key is None:
                problems.append("OPENROUTER__API_KEY")
            if self.exa.api_key is None:
                problems.append("EXA__API_KEY")
            problems += self._missing_anthropic()
        if process in WEBHOOK_PROCESSES and self.telegram.mode == "webhook":
            problems += self._missing_webhook()
        return problems

    def _missing_anthropic(self) -> list[str]:
        """The Anthropic key, which `ANTHROPIC__MODE=default` needs to start."""
        if self.anthropic.mode == "default" and self.anthropic.api_key is None:
            return ["ANTHROPIC__API_KEY (ANTHROPIC__MODE=default)"]
        return []

    def _missing_webhook(self) -> list[str]:
        """Webhook settings the bot still lacks."""
        missing = []
        if self.telegram.webhook_secret is None:
            missing.append("TELEGRAM__WEBHOOK_SECRET")
        if not self.telegram.webhook_url:
            missing.append("TELEGRAM__WEBHOOK_URL")
        return missing

    def cors_app_origins(self) -> list[str]:
        """Origins of the id, sp, staff, admin, lms, app, library and admission apps."""
        urls = self.urls
        return _origins(
            urls.id,
            urls.sp,
            urls.staff,
            urls.admin,
            urls.lms,
            urls.app,
            urls.library,
            urls.admission,
        )

    def cors_share_origins(self) -> list[str]:
        """Origin of the static share app."""
        return _origins(self.urls.share)


def _production_problems(settings: Settings) -> list[str]:
    """Names of shared settings that still hold development defaults or fake modes.

    Only settings every process receives belong here; the API keys that only `api` and
    `worker` get are checked in `Settings.require_production_ready`.
    """
    urls = settings.urls.model_dump().values()
    checks = {
        "TOKENS__SERVICE_TOKEN": settings.tokens.service_token.get_secret_value()
        == DEV_SERVICE_TOKEN,
        "TOKENS__REFRESH_COOKIE_SECURE=true": not settings.tokens.refresh_cookie_secure,
        "TOKENS__REFRESH_COOKIE_SAMESITE=lax": settings.tokens.refresh_cookie_samesite
        == "none",
        "S3__SECRET_KEY": settings.s3.secret_key.get_secret_value() == DEV_S3_SECRET,
        "S3__ACCESS_KEY": settings.s3.access_key == DEV_S3_ACCESS_KEY,
        "DATABASE__URL": settings.database.url == DEV_DATABASE_URL
        or ":ihsp@" in settings.database.url,
        "REDIS__URL": "@" not in settings.redis.url,
        # The dev bot token is blanked above: the bot and identity then use the default
        # bot's Vault token and refuse to work without one.
        "TELEGRAM__MODE=webhook": settings.telegram.mode == "fake",
        "EMIS__MODE=real": settings.emis.mode != "real",
        "OPENROUTER__MODE=real": settings.openrouter.mode != "real",
        "EXA__MODE=real": settings.exa.mode != "real",
        "URLS__* (no localhost URLs)": any("localhost" in str(u) for u in urls),
    }
    return [name for name, is_default in checks.items() if is_default]


def _origins(*values: str) -> list[str]:
    return [value.rstrip("/") for value in values]


def load_settings() -> Settings:
    """Build Settings from the process environment and the files in IHSP_ENV_FILE.

    `IHSP_ENV_FILE` is a comma list of dotenv files (later files win, `?name` is
    optional); invalid values raise `SettingsError` listing every bad variable.
    """
    from app.settings_loader import load_settings as load

    return load()
