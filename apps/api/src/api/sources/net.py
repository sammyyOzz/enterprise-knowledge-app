"""
Fetching URLs that users typed, without letting them point the server at itself.

A user who can add a web source chooses which URLs the server requests. Without checks,
"http://db:5432", "http://169.254.169.254/latest/meta-data/" (cloud credentials) or
"http://localhost:9000" (object storage) would all be fetched from inside our network (SSRF).
So every URL, and every redirect hop, must resolve only to public addresses, unless the
deployment explicitly allows private networks (an intranet it trusts).

Residual risk: the address is checked, then httpx resolves the name again to connect, so a
DNS server that changes its answer in between (DNS rebinding) could still slip through.
The renderer runs on a network with no route to our services, which limits the damage.
"""

import ipaddress
import socket
from dataclasses import dataclass
from email.message import Message
from urllib.parse import urljoin, urlsplit

import httpx

from api.sources.base import SourceError

USER_AGENT = "KnowledgeBaseBot/1.0 (+self-hosted document indexer)"
HTML_TYPES = {"text/html", "application/xhtml+xml"}
MAX_REDIRECTS = 5


class FetchError(SourceError):
    pass


def resolve(host: str) -> list[str]:
    """Every address the name resolves to. A module function so tests can replace it."""
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise FetchError(f"Could not resolve {host}") from exc
    return sorted({info[4][0] for info in infos})


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def check_url(url: str, *, allow_private: bool) -> str:
    """Return the URL if it may be fetched, else raise FetchError with a user-safe reason."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise FetchError("Only http and https URLs can be added")
    if not parts.hostname:
        raise FetchError("The URL has no host name")
    if parts.username or parts.password:
        raise FetchError("URLs with a user name or password can't be added")
    if allow_private:
        return url
    for address in resolve(parts.hostname):
        if not _is_public(address):
            raise FetchError(f"{parts.hostname} is a private or local address, which isn't allowed")
    return url


@dataclass
class Fetched:
    url: str  # after redirects
    status: int
    content_type: str  # lower case, without parameters
    headers: httpx.Headers
    data: bytes | None  # None when the caller chose not to read the body

    @property
    def filename(self) -> str | None:
        """The file name from a Content-Disposition header, if any."""
        value = self.headers.get("content-disposition")
        if not value:
            return None
        message = Message()
        message["content-disposition"] = value
        return message.get_filename()


def fetch(
    client: httpx.Client,
    url: str,
    *,
    allow_private: bool,
    max_bytes: int,
    headers: dict | None = None,
    read_body=lambda content_type: True,
) -> Fetched:
    """
    GET a URL, following redirects by hand so each hop is checked. Error statuses raise.
    `read_body(content_type)` can return False to skip the body (e.g. HTML the renderer
    will load itself).
    """
    request_headers = {"User-Agent": USER_AGENT, **(headers or {})}
    for _ in range(MAX_REDIRECTS + 1):
        check_url(url, allow_private=allow_private)
        try:
            with client.stream("GET", url, headers=request_headers, follow_redirects=False) as response:
                if response.is_redirect:
                    location = response.headers.get("location")
                    if not location:
                        raise FetchError(f"{url} redirected without a location")
                    url = urljoin(url, location)
                    continue
                if response.status_code >= 400:
                    raise FetchError(f"{url} returned HTTP {response.status_code}")
                content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
                data = None
                if read_body(content_type):
                    declared = response.headers.get("content-length")
                    if declared and declared.isdigit() and int(declared) > max_bytes:
                        raise FetchError(f"{url} is larger than {max_bytes // (1024 * 1024)} MB")
                    body = bytearray()
                    for block in response.iter_bytes():
                        body.extend(block)
                        if len(body) > max_bytes:
                            raise FetchError(f"{url} is larger than {max_bytes // (1024 * 1024)} MB")
                    data = bytes(body)
                return Fetched(str(response.url), response.status_code, content_type, response.headers, data)
        except httpx.TimeoutException as exc:
            raise FetchError(f"{url} took too long to respond") from exc
        except httpx.HTTPError as exc:
            raise FetchError(f"Could not fetch {url}") from exc
    raise FetchError(f"{url} redirected too many times")
