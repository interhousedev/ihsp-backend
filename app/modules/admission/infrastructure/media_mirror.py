"""Mirror external images into S3 under `admission/org-media/<sha256>.<ext>`."""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urljoin, urlsplit

from app.modules.admission.domain.errors import MediaUnreachableError

import httpx
from aiobotocore.config import AioConfig
from aiobotocore.session import get_session

USER_AGENT = (
    "IHT-Admission-MediaMirror/1.1"
    " (+https://github.com/interhousedev/ihsp-backend; admission.ihsu.uz)"
)
"""Wikimedia rejects or throttles clients without a descriptive agent and contact."""
MAX_BYTES = 5 * 1024 * 1024
TIMEOUT_SECONDS = 10.0
MAX_REDIRECTS = 3
RETRIES = 4
"""Extra attempts after HTTP 429 or 503."""
MAX_RETRY_WAIT = 30.0
WIKIMEDIA_HOST = "upload.wikimedia.org"
THUMB_WIDTH = 500
PREFIX = "admission/org-media/"
EXTENSIONS = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
}
"""SVG is rejected on purpose: it can carry scripts."""

Put = Callable[[str, bytes, str], Awaitable[None]]
Resolve = Callable[[str], Awaitable[list[str]]]
Sleep = Callable[[float], Awaitable[None]]


class _Throttled(Exception):
    def __init__(self, wait: float) -> None:
        self.wait = wait


def raster_source(url: str) -> str:
    """Return the PNG thumbnail address of a Wikimedia SVG original, else `url`.

    `upload.wikimedia.org/wikipedia/<wiki>/<a>/<ab>/<Name>.svg` becomes
    `.../wikipedia/<wiki>/thumb/<a>/<ab>/<Name>.svg/500px-<Name>.svg.png`.
    """
    parts = urlsplit(url)
    segments = parts.path.split("/")
    if (
        parts.hostname != WIKIMEDIA_HOST
        or len(segments) != 6
        or segments[1] != "wikipedia"
        or not segments[5].lower().endswith(".svg")
    ):
        return url
    _, _, wiki, a, ab, name = segments
    path = f"/wikipedia/{wiki}/thumb/{a}/{ab}/{name}/{THUMB_WIDTH}px-{name}.png"
    return f"https://{WIKIMEDIA_HOST}{path}"


def _retry_wait(response: httpx.Response, attempt: int) -> float:
    value = response.headers.get("retry-after", "")
    wait = float(value) if value.isdigit() else 2.0 ** (attempt + 1)
    return min(wait, MAX_RETRY_WAIT)


def sniff_type(data: bytes) -> str | None:
    """Return the image type of the leading bytes, or None."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return None


async def resolve_host(host: str) -> list[str]:
    """Return the addresses of a host."""
    infos = await asyncio.get_running_loop().getaddrinfo(host, None)
    return list({str(i[4][0]) for i in infos})


def _public(addresses: list[str]) -> bool:
    return bool(addresses) and all(
        ipaddress.ip_address(a.split("%")[0]).is_global for a in addresses
    )


class S3Put:
    """Writes objects with the internal S3 endpoint."""

    def __init__(
        self,
        *,
        endpoint_url: str,
        region: str,
        access_key: str,
        secret_key: str,
        bucket: str,
        acl: str = "",
    ) -> None:
        """Keep the connection settings; a client is opened per write."""
        self._acl = acl
        self._args: dict[str, Any] = {
            "endpoint_url": endpoint_url,
            "region_name": region,
            "aws_access_key_id": access_key,
            "aws_secret_access_key": secret_key,
            "config": AioConfig(
                signature_version="s3v4", s3={"addressing_style": "path"}
            ),
        }
        self._bucket = bucket

    async def __call__(self, key: str, data: bytes, content_type: str) -> None:
        """Write one object."""
        async with get_session().create_client("s3", **self._args) as client:
            extra = {"ACL": self._acl} if self._acl else {}
            await client.put_object(
                Bucket=self._bucket,
                Key=key,
                Body=data,
                ContentType=content_type,
                **extra,
            )


class HttpS3MediaMirror:
    """Downloads an image over https and stores it content-addressed."""

    def __init__(
        self,
        put: Put,
        public_base: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        resolve: Resolve = resolve_host,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        """`public_base` is `<public endpoint>/<bucket>`, without a trailing slash."""
        self._put = put
        self._base = public_base.rstrip("/")
        self.own_prefix = f"{self._base}/{PREFIX}"
        self._transport = transport
        self._resolve = resolve
        self._sleep = sleep

    async def mirror(self, url: str) -> str:
        """Return the storage URL for `url`; own URLs are kept."""
        if url.startswith(self.own_prefix):
            return url
        data = await self._download(raster_source(url), url)
        content_type = sniff_type(data)
        if content_type is None:
            raise MediaUnreachableError(params={"url": url})
        key = f"{PREFIX}{hashlib.sha256(data).hexdigest()}.{EXTENSIONS[content_type]}"
        try:
            await self._put(key, data, content_type)
        except Exception as exc:
            raise MediaUnreachableError(params={"url": url}) from exc
        return f"{self._base}/{key}"

    async def _download(self, source: str, url: str) -> bytes:
        """Fetch `source`, waiting and retrying when the host throttles."""
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(TIMEOUT_SECONDS),
                headers={"User-Agent": USER_AGENT, "Accept": "image/*"},
                transport=self._transport,
            ) as client:
                for attempt in range(RETRIES + 1):
                    try:
                        return await self._fetch(client, source, attempt)
                    except _Throttled as throttled:
                        if attempt == RETRIES:
                            break
                        await self._sleep(throttled.wait)
        except (httpx.HTTPError, OSError, KeyError, ValueError) as exc:
            raise MediaUnreachableError(params={"url": url}) from exc
        raise MediaUnreachableError(params={"url": url})

    async def _fetch(self, client: httpx.AsyncClient, url: str, attempt: int) -> bytes:
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            address = await self._check_host(current)
            response = await self._send(client, current, address)
            try:
                if response.is_redirect:
                    current = urljoin(current, response.headers["location"])
                    continue
                if response.status_code in (429, 503):
                    raise _Throttled(_retry_wait(response, attempt))
                return await self._read(response)
            finally:
                await response.aclose()
        raise ValueError("too many redirects")

    async def _check_host(self, url: str) -> str:
        """Return the validated address to connect to."""
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname:
            raise ValueError("not https")
        addresses = await self._resolve(parts.hostname)
        if not _public(addresses):
            raise ValueError("not a public host")
        return addresses[0]

    @staticmethod
    async def _send(
        client: httpx.AsyncClient, url: str, address: str
    ) -> httpx.Response:
        """Open the request on the validated address (DNS-rebinding defence).

        The Host header and the TLS server name keep the original host.
        """
        parts = urlsplit(url)
        host = parts.hostname or ""
        ip_host = f"[{address}]" if ":" in address else address
        netloc = f"{ip_host}:{parts.port}" if parts.port else ip_host
        authority = f"{host}:{parts.port}" if parts.port else host
        request = client.build_request(
            "GET",
            parts._replace(netloc=netloc).geturl(),
            headers={"Host": authority},
            extensions={"sni_hostname": host},
        )
        return await client.send(request, stream=True)

    @staticmethod
    async def _read(response: httpx.Response) -> bytes:
        if response.status_code != 200:
            raise ValueError(f"status {response.status_code}")
        declared = response.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > MAX_BYTES:
            raise ValueError("too large")
        buf = bytearray()
        async for chunk in response.aiter_bytes():
            buf += chunk
            if len(buf) > MAX_BYTES:
                raise ValueError("too large")
        return bytes(buf)


def build_media_mirror(settings: object) -> HttpS3MediaMirror:
    """Build the mirror from the application settings."""
    s3 = settings.s3  # type: ignore[attr-defined]
    put = S3Put(
        endpoint_url=s3.endpoint_url,
        region=s3.region,
        access_key=s3.access_key,
        secret_key=s3.secret_key.get_secret_value(),
        bucket=s3.bucket,
        acl=settings.admission.media_acl,  # type: ignore[attr-defined]
    )
    # Stored URLs point at the API route that redirects to a presigned GET: the
    # bucket is private (the provider ignores public-read ACLs).
    api = settings.urls.api  # type: ignore[attr-defined]
    return HttpS3MediaMirror(put, media_route_base(api))


def media_route_base(api_url: str) -> str:
    """Return `<api>/v1`: `<base>/<key>` is the media route of an object key."""
    return f"{api_url.rstrip('/')}/v1"
