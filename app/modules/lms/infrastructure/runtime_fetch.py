"""SSRF-safe download of a runtime source into a temporary file.

The URL is typed by an administrator, but it is still fetched by the server, so it is
treated as untrusted: https on port 443 only, no credentials in the URL, the host must
resolve to public addresses only and the connection goes to the checked address (with
the Host header and SNI of the name), so a second DNS answer cannot redirect it.
Redirects are followed by hand and every hop is checked again. The body is streamed to
disk and cut at the size cap.
"""

import asyncio
import hashlib
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from app.modules.lms.ports.runtime_assets import (
    FetchedSource,
    Progress,
    RuntimeFetchError,
)

import httpx

MAX_REDIRECTS = 5
_TIMEOUT = httpx.Timeout(60.0, connect=10.0)
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_PROGRESS_STEP = 4 * 1024 * 1024
Resolver = Callable[[str], Awaitable[list[str]]]


async def system_resolver(host: str) -> list[str]:
    """Resolve a host name to its addresses with the system resolver."""
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise RuntimeFetchError("DNS lookup failed") from exc
    return list(dict.fromkeys(str(info[4][0]).split("%", 1)[0] for info in infos))


def is_public(address: str) -> bool:
    """True for a globally routable unicast address (IPv4-mapped IPv6 unwrapped)."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return is_public(str(ip.ipv4_mapped))
    return ip.is_global and not ip.is_multicast


def check_url(url: str) -> tuple[str, str]:
    """Return (host, path with query) of a plain public https URL, or raise."""
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError as exc:
        raise RuntimeFetchError("malformed URL") from exc
    if parts.scheme != "https" or parts.username or parts.password:
        raise RuntimeFetchError("only plain https URLs are allowed")
    if port not in (None, 443) or not host or not host.isascii():
        raise RuntimeFetchError("port or host not allowed")
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        pass
    else:
        raise RuntimeFetchError("use a host name, not an IP address")
    path = parts.path or "/"
    return host, path + (f"?{parts.query}" if parts.query else "")


class SafeRuntimeFetcher:
    """Downloads one public https URL under the rules above."""

    def __init__(
        self,
        *,
        resolver: Resolver = system_resolver,
        transport: httpx.AsyncBaseTransport | None = None,
        user_agent: str = "ihsp-runtime-fetcher/1",
    ) -> None:
        """Store the resolver and transport (both replaceable in tests)."""
        self._resolver = resolver
        self._transport = transport
        self._user_agent = user_agent

    async def fetch(
        self, url: str, dest: Path, *, max_bytes: int, progress: Progress
    ) -> FetchedSource:
        """Download the file to ``dest``; every hop is checked again."""
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            host, path = check_url(current)
            address = await self._public_address(host)
            result = await self._get_once(
                host, path, address, dest, max_bytes, progress
            )
            if isinstance(result, FetchedSource):
                return result
            current = urljoin(f"https://{host}{path}", result)
        raise RuntimeFetchError("too many redirects")

    async def _public_address(self, host: str) -> str:
        addresses = await self._resolver(host)
        if not addresses or not all(is_public(a) for a in addresses):
            raise RuntimeFetchError("host resolves to a non-public address")
        return addresses[0]

    async def _get_once(
        self,
        host: str,
        path: str,
        address: str,
        dest: Path,
        max_bytes: int,
        progress: Progress,
    ) -> FetchedSource | str:
        """Return the file, or the Location of a redirect."""
        ip_host = f"[{address}]" if ":" in address else address
        request = httpx.Request(
            "GET",
            f"https://{ip_host}{path}",
            headers={"Host": host, "Accept": "*/*", "User-Agent": self._user_agent},
            extensions={"sni_hostname": host},
        )
        async with httpx.AsyncClient(
            transport=self._transport, timeout=_TIMEOUT, follow_redirects=False
        ) as client:
            try:
                response = await client.send(request, stream=True)
            except httpx.HTTPError as exc:
                raise RuntimeFetchError(
                    f"connection failed: {type(exc).__name__}"
                ) from exc
            try:
                return await self._read(response, dest, max_bytes, progress)
            except httpx.HTTPError as exc:
                raise RuntimeFetchError(
                    f"download failed: {type(exc).__name__}"
                ) from exc
            finally:
                await response.aclose()

    async def _read(
        self,
        response: httpx.Response,
        dest: Path,
        max_bytes: int,
        progress: Progress,
    ) -> FetchedSource | str:
        if response.status_code in _REDIRECTS:
            location: str | None = response.headers.get("location")
            if not location:
                raise RuntimeFetchError("redirect without a location")
            return location
        if response.status_code != 200:
            raise RuntimeFetchError(f"the server answered HTTP {response.status_code}")
        declared = response.headers.get("content-length", "")
        total = int(declared) if declared.isdigit() else None
        if total is not None and total > max_bytes:
            raise RuntimeFetchError(f"the file is larger than {max_bytes} bytes")
        digest = hashlib.sha256()
        size = 0
        reported = 0
        await progress(0, total)
        with dest.open("wb") as out:
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > max_bytes:
                    raise RuntimeFetchError(
                        f"the file is larger than {max_bytes} bytes"
                    )
                digest.update(chunk)
                out.write(chunk)
                if size - reported >= _PROGRESS_STEP:
                    reported = size
                    await progress(size, total)
        await progress(size, total)
        return FetchedSource(path=dest, size=size, sha256=digest.hexdigest())
