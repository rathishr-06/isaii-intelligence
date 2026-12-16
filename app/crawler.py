"""Polite, restricted crawler for a company's PUBLIC website.

Safety limits:

* Only ``http``/``https`` URLs, on standard ports.
* Only the start URL's host (no wandering to other sites).
* Hostnames that resolve to private, loopback, link-local or reserved IP
  addresses are refused. This blocks the crawler from being used to reach
  internal services (SSRF).
* Redirects are followed manually (max 3) and every hop is re-validated.
* ``robots.txt`` is respected.
* A hard cap on pages, a per-request timeout and a per-page byte limit.
* Only ``text/html`` pages are processed.

Known limitation: DNS could change between the check and the request (DNS
rebinding). For a local prototype this is acceptable. A production system
would pin the resolved IP.
"""

from __future__ import annotations

import ipaddress
import logging
import socket
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable
from urllib import robotparser
from urllib.parse import urldefrag, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

log = logging.getLogger(__name__)

SKIP_EXTENSIONS = (
    ".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".ico", ".css", ".js", ".zip",
    ".mp4", ".mp3", ".avi", ".mov", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".xml", ".json",
)
REMOVE_TAGS = ("script", "style", "noscript", "svg", "iframe", "form", "nav", "footer", "header", "aside")


class CrawlError(Exception):
    def __init__(self, message: str, http_status: int = 400):
        super().__init__(message)
        self.message = message
        self.http_status = http_status


@dataclass
class FetchResponse:
    status: int
    headers: dict
    body: bytes
    url: str


@dataclass
class CrawledPage:
    url: str
    title: str
    text: str
    fetched_bytes: int
    duration_ms: float


@dataclass
class CrawlResult:
    start_url: str
    pages: list[CrawledPage] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    duration_ms: float = 0.0


def _default_resolver(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    return sorted({info[4][0] for info in infos})


def validate_public_url(url: str, resolver: Callable[[str], list[str]] = _default_resolver) -> str:
    """Return a normalised URL or raise CrawlError if it is not a safe public URL."""
    if not isinstance(url, str) or len(url) > 2048:
        raise CrawlError("Invalid URL.")
    url = url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise CrawlError("Only http:// and https:// URLs are allowed.")
    if not parsed.hostname:
        raise CrawlError("URL has no hostname.")
    if parsed.username or parsed.password:
        raise CrawlError("URLs with embedded credentials are not allowed.")
    if parsed.port not in (None, 80, 443):
        raise CrawlError("Only standard ports (80/443) are allowed.")
    host = parsed.hostname.lower()
    if host == "localhost" or host.endswith(".localhost") or host.endswith(".local") or host.endswith(".internal"):
        raise CrawlError("Local hostnames are not allowed.")
    try:
        addresses = [host] if _is_ip(host) else resolver(host)
    except (socket.gaierror, UnicodeError, OSError) as exc:
        raise CrawlError(f"Could not resolve host '{host}'.") from exc
    if not addresses:
        raise CrawlError(f"Could not resolve host '{host}'.")
    for addr in addresses:
        ip = ipaddress.ip_address(addr.split("%")[0])
        if not ip.is_global or ip.is_multicast:
            raise CrawlError("The URL points to a private or non-public network address, which is not allowed.")
    return urldefrag(url)[0]


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def html_to_text(html: bytes | str) -> tuple[str, str, list[str]]:
    """Return (title, visible text, raw hrefs)."""
    soup = BeautifulSoup(html, "html.parser")
    title = (soup.title.string or "").strip() if soup.title and soup.title.string else ""
    hrefs = [a.get("href") for a in soup.find_all("a", href=True)]
    for tag in soup(REMOVE_TAGS):
        tag.decompose()
    main = soup.find("main") or soup.find("article") or soup.body or soup
    lines = [line.strip() for line in main.get_text("\n").splitlines()]
    text = "\n".join(line for line in lines if line)
    return title, text, hrefs


class SafeCrawler:
    def __init__(
        self,
        user_agent: str,
        timeout: float = 10.0,
        max_page_bytes: int = 2_000_000,
        fetcher: Callable[[str], FetchResponse] | None = None,
        resolver: Callable[[str], list[str]] = _default_resolver,
        respect_robots: bool = True,
    ):
        self.user_agent = user_agent
        self.timeout = timeout
        self.max_page_bytes = max_page_bytes
        self.resolver = resolver
        self._fetch_raw = fetcher or self._requests_fetch
        self.respect_robots = respect_robots

    # ----------------------------------------------------------- networking
    def _requests_fetch(self, url: str) -> FetchResponse:
        with requests.get(
            url,
            headers={"User-Agent": self.user_agent, "Accept": "text/html,application/xhtml+xml"},
            timeout=self.timeout,
            allow_redirects=False,
            stream=True,
        ) as resp:
            body = b""
            for chunk in resp.iter_content(65536):
                body += chunk
                if len(body) > self.max_page_bytes:
                    raise CrawlError(f"Page larger than {self.max_page_bytes} bytes.")
            return FetchResponse(resp.status_code, {k.lower(): v for k, v in resp.headers.items()}, body, url)

    def fetch(self, url: str, max_redirects: int = 3) -> FetchResponse:
        current = validate_public_url(url, self.resolver)
        for _ in range(max_redirects + 1):
            resp = self._fetch_raw(current)
            if resp.status in (301, 302, 303, 307, 308) and resp.headers.get("location"):
                current = validate_public_url(urljoin(current, resp.headers["location"]), self.resolver)
                continue
            resp.url = current
            return resp
        raise CrawlError("Too many redirects.")

    def _robots(self, start_url: str) -> robotparser.RobotFileParser | None:
        if not self.respect_robots:
            return None
        parsed = urlparse(start_url)
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        rp = robotparser.RobotFileParser()
        try:
            resp = self.fetch(robots_url)
            if resp.status >= 400:
                rp.parse([])  # no robots.txt: everything allowed
            else:
                rp.parse(resp.body.decode("utf-8", "replace").splitlines())
        except Exception:
            rp.parse([])
        return rp

    # ----------------------------------------------------------------- crawl
    def crawl(self, start_url: str, max_pages: int, on_page: Callable[[CrawledPage], None] | None = None) -> CrawlResult:
        t0 = time.perf_counter()
        start = validate_public_url(start_url, self.resolver)
        host = urlparse(start).hostname
        robots = self._robots(start)
        result = CrawlResult(start_url=start)
        queue: deque[str] = deque([start])
        seen = {start}
        while queue and len(result.pages) < max_pages:
            url = queue.popleft()
            if robots and not robots.can_fetch(self.user_agent, url):
                result.skipped.append({"url": url, "reason": "disallowed by robots.txt"})
                continue
            p0 = time.perf_counter()
            try:
                resp = self.fetch(url)
            except CrawlError as exc:
                result.skipped.append({"url": url, "reason": exc.message})
                continue
            except requests.RequestException as exc:
                result.skipped.append({"url": url, "reason": f"network error: {type(exc).__name__}"})
                continue
            if urlparse(resp.url).hostname != host:
                result.skipped.append({"url": url, "reason": "redirected to another site"})
                continue
            if resp.status != 200:
                result.skipped.append({"url": url, "reason": f"HTTP {resp.status}"})
                continue
            ctype = resp.headers.get("content-type", "")
            if "html" not in ctype:
                result.skipped.append({"url": url, "reason": f"not HTML ({ctype or 'unknown type'})"})
                continue
            title, text, hrefs = html_to_text(resp.body)
            page = CrawledPage(resp.url, title, text, len(resp.body), round((time.perf_counter() - p0) * 1000, 2))
            if text.strip():
                result.pages.append(page)
                if on_page:
                    on_page(page)
            else:
                result.skipped.append({"url": url, "reason": "no visible text"})
            for href in hrefs:
                nxt = urldefrag(urljoin(resp.url, href))[0]
                parsed = urlparse(nxt)
                if parsed.scheme not in ("http", "https") or parsed.hostname != host:
                    continue
                if parsed.path.lower().endswith(SKIP_EXTENSIONS) or nxt in seen:
                    continue
                seen.add(nxt)
                queue.append(nxt)
        result.duration_ms = round((time.perf_counter() - t0) * 1000, 2)
        return result
