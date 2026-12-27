import asyncio
import ipaddress
import socket

from aiohttp import ClientError, ClientSession, ClientTimeout, DummyCookieJar, TCPConnector
from aiohttp.abc import AbstractResolver, ResolveResult
from pydantic import BaseModel, Field
from yarl import URL

from src.worker.error import IngestionError
from src.worker.utils import retry_delay


class SnapshotMetadata(BaseModel):
    url: str = Field(max_length=4096)
    mime_type: str = Field(max_length=255)


def public_address(host: str) -> bool:
    address = ipaddress.ip_address(host)
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped:
            return public_address(str(address.ipv4_mapped))
        # Do not allow addresses translated through well-known NAT64 or transition prefixes.
        if (
            address.sixtofour
            or address.teredo
            or address in ipaddress.ip_network("64:ff9b::/96")
            or address in ipaddress.ip_network("64:ff9b:1::/48")
        ):
            return False
    return address.is_global and not address.is_multicast and not address.is_reserved


class PublicResolver(AbstractResolver):
    async def resolve(
        self, host: str, port: int = 0, family: socket.AddressFamily = socket.AF_UNSPEC
    ) -> list[ResolveResult]:
        answers = await asyncio.get_running_loop().getaddrinfo(
            host, port, family=family, type=socket.SOCK_STREAM
        )
        if not answers or any(not public_address(str(answer[4][0])) for answer in answers):
            raise IngestionError("UNSAFE_URL", "The URL must resolve to a public destination.")
        return [
            ResolveResult(
                hostname=host,
                host=str(answer[4][0]),
                port=port,
                family=answer[0],
                proto=answer[2],
                flags=socket.AI_NUMERICHOST,
            )
            for answer in answers
        ]

    async def close(self) -> None:
        pass


def check_url(url: URL) -> None:
    if (
        url.scheme not in {"http", "https"}
        or not url.host
        or url.user is not None
        or url.password is not None
        or url.port not in {80, 443}
        or len(str(url)) > 4096
        or "%" in url.host
    ):
        raise IngestionError("UNSAFE_URL", "Use a public HTTP or HTTPS URL on a standard port.")
    try:
        ipaddress.ip_address(url.host)
    except ValueError:
        # Noncanonical IPv4 literals are rejected by aiohttp or passed through PublicResolver.
        return
    if not public_address(url.host):
        raise IngestionError("UNSAFE_URL", "The URL must resolve to a public destination.")


async def download(
    address: str, limit: int, *, origin: URL | None = None
) -> tuple[SnapshotMetadata, bytes]:
    try:
        url = URL(address)
        connector = TCPConnector(resolver=PublicResolver(), use_dns_cache=False, force_close=True)
        async with (
            asyncio.timeout(45),
            ClientSession(
                connector=connector,
                timeout=ClientTimeout(total=20, connect=5, sock_read=8),
                auto_decompress=False,
                cookie_jar=DummyCookieJar(),
                headers={"Accept-Encoding": "identity", "User-Agent": "SamebenchIndex/1"},
            ) as client,
        ):
            for _ in range(6):
                check_url(url)
                if origin is not None and url.origin() != origin:
                    raise IngestionError(
                        "UNSAFE_URL", "Browser resources must stay on the original origin."
                    )
                if url.host and (
                    url.host.rstrip(".").lower().split(".")[-2:] == ["youtube", "com"]
                    or url.host.rstrip(".").lower() == "youtu.be"
                ):
                    raise IngestionError(
                        "YOUTUBE_ACCESS_REQUIRED", "An authorized timed-caption source is required."
                    )
                async with client.get(url.with_fragment(None), allow_redirects=False) as response:
                    if (
                        response.status in {301, 302, 303, 307, 308}
                        and "Location" in response.headers
                    ):
                        target = url.join(URL(response.headers["Location"]))
                        if url.scheme == "https" and target.scheme != "https":
                            raise IngestionError(
                                "UNSAFE_URL", "HTTPS redirects must stay on HTTPS."
                            )
                        url = target
                        continue
                    if response.status != 200:
                        raise IngestionError(
                            "URL_UNAVAILABLE",
                            "The public source could not be downloaded.",
                            retryable=response.status >= 500 or response.status in {408, 429},
                            retry_after=retry_delay(response.headers.get("Retry-After")),
                        )
                    if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                        raise IngestionError(
                            "UNSUPPORTED_ENCODING",
                            "The server did not send an uncompressed response.",
                        )
                    if (response.content_length or 0) > limit:
                        raise IngestionError(
                            "INPUT_TOO_LARGE", "Input exceeds the worker byte limit."
                        )
                    content = bytearray()
                    async for chunk in response.content.iter_chunked(65536):
                        content.extend(chunk)
                        if len(content) > limit:
                            raise IngestionError(
                                "INPUT_TOO_LARGE", "Input exceeds the worker byte limit."
                            )
                    return SnapshotMetadata(
                        url=str(url.with_fragment(None)), mime_type=response.content_type
                    ), bytes(content)
    except (ClientError, TimeoutError, OSError) as exc:
        raise IngestionError(
            "URL_UNAVAILABLE", "The public source could not be downloaded.", retryable=True
        ) from exc
    except ValueError as exc:
        raise IngestionError("UNSAFE_URL", "The source URL is invalid.") from exc
    raise IngestionError("TOO_MANY_REDIRECTS", "The source URL redirects too many times.")
