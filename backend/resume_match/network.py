"""Bounded public-web requests. No login, cookies, proxy bypass, or private-network targets."""
from dataclasses import dataclass
import ipaddress
import json
import socket
import time
from urllib.parse import urlsplit, urljoin

import requests


class FetchError(ValueError):
    def __init__(self, message, status=None, kind=None):
        super().__init__(message)
        self.status = status
        self.kind = kind


@dataclass(frozen=True)
class WebResponse:
    url: str
    text: str
    content_type: str
    body: bytes = b""
    redirect_to: str | None = None


def normalize_url(value: str) -> str:
    value = value.strip()
    if not value:
        raise FetchError("Enter a public website or profile URL.")
    if "://" not in value:
        value = "https://" + value
    return value


def public_url(value: str, *, resolve=True) -> str:
    """Reject credentials, private/reserved addresses, and non-web ports."""
    url = normalize_url(value)
    try:
        p = urlsplit(url)
        port = p.port
    except ValueError as exc:
        raise FetchError("Invalid URL.") from exc
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password:
        raise FetchError("Only public HTTP/HTTPS URLs without credentials are supported.")
    if port is not None and port != (443 if p.scheme == "https" else 80):
        raise FetchError("Only standard web ports are allowed.")
    host = p.hostname.lower().rstrip(".")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".home")):
        raise FetchError("Private/local network URLs are not supported.")
    try:
        literal = ipaddress.ip_address(host)
        if not literal.is_global:
            raise FetchError("Private/reserved IP addresses are not supported.")
    except ValueError as exc:
        if isinstance(exc, FetchError):
            raise
    if resolve:
        try:
            addresses = socket.getaddrinfo(host, port or (443 if p.scheme == "https" else 80),
                                           type=socket.SOCK_STREAM)
            if not addresses or any(not ipaddress.ip_address(a[4][0].split("%")[0]).is_global for a in addresses):
                raise FetchError("Website resolves to a private/reserved network.")
        except socket.gaierror as exc:
            raise FetchError(f"Could not resolve {host}. Check the URL, DNS and internet connection.", kind="dns") from exc
    return url


def fetch(url: str, *, accept="text/html,application/json;q=0.9,*/*;q=0.1",
          max_bytes=10_000_000, timeout=9, follow_redirects=True) -> WebResponse:
    """Read bounded public HTTP content and re-check every redirect target."""
    current = url
    started = time.monotonic()
    headers = {"User-Agent": "ResumeMatchAI/2.0 (public job/profile reader; academic project)",
               "Accept": accept}
    session = requests.Session()
    # Avoid inherited credentials, cookies or proxies for arbitrary websites.
    session.trust_env = False
    try:
        for _ in range(4):
            current = public_url(current)
            try:
                with session.get(current, headers=headers, timeout=(5, timeout), stream=True,
                                 allow_redirects=False) as response:
                    if response.is_redirect:
                        location = response.headers.get("Location")
                        if not location:
                            raise FetchError("Website returned an invalid redirect.")
                        target = public_url(urljoin(current, location), resolve=False)
                        if not follow_redirects:
                            return WebResponse(response.url, "", response.headers.get("Content-Type", ""), redirect_to=target)
                        current = target
                        session.cookies.clear()
                        continue
                    status = response.status_code
                    if status == 404:
                        raise FetchError("The public page or account was not found (404).", status)
                    if status in (401, 403):
                        raise FetchError("This source requires access or has blocked automated requests (401/403).", status)
                    if status == 429:
                        raise FetchError("This source is rate-limiting requests. Try again later (429).", status)
                    if not 200 <= status < 300:
                        raise FetchError(f"The website returned HTTP {status}.", status)
                    if int(response.headers.get("Content-Length", "0") or "0") > max_bytes:
                        raise FetchError("This page exceeds the allowed download size.")
                    chunks, size = [], 0
                    for chunk in response.iter_content(chunk_size=65536):
                        if time.monotonic() - started > 35:
                            raise FetchError("The website took too long to respond.")
                        size += len(chunk)
                        if size > max_bytes:
                            raise FetchError("This page exceeds the allowed download size.")
                        chunks.append(chunk)
                    encoding = response.encoding or "utf-8"
                    body = b"".join(chunks)
                    mime = response.headers.get("Content-Type", "")
                    text = "" if "pdf" in mime.lower() or body.startswith(b"%PDF-") else body.decode(encoding, errors="replace")
                    return WebResponse(response.url, text, mime, body=body)
            except requests.RequestException as exc:
                raise FetchError("Could not reach the public source. Check internet access or try another source.") from exc
        raise FetchError("The website redirected too many times.")
    finally:
        session.close()


def fetch_json(url: str):
    response = fetch(url, accept="application/json", max_bytes=8_000_000)
    try:
        return json.loads(response.text)
    except (ValueError, TypeError) as exc:
        raise FetchError("The public API did not return readable JSON.") from exc
