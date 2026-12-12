"""
Web pages: one page, or a crawl of a site section.

HTML is reduced to its main content (trafilatura), which drops navigation, cookie banners and
footers that would otherwise be embedded with every page and pull unrelated pages into search
results. Headings and tables survive as Markdown, so the Markdown parser keeps section paths
for citations. Links to PDFs, Word files and other supported files are fetched as files.

Pages that build their content with JavaScript come back empty over plain HTTP, so when a
renderer is configured (apps/renderer: headless Chrome via Puppeteer), HTML is loaded there.
"""

import logging
import time
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import httpx
import lxml.html
import trafilatura

from api.core.config import app_config
from api.sources.base import (
    Connector,
    Item,
    SkippedItem,
    SourceError,
    SourceItem,
    markdown_document,
)
from api.sources.net import HTML_TYPES, USER_AGENT, Fetched, FetchError, check_url, fetch

logger = logging.getLogger(__name__)

FILE_TYPES = {
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "text/csv": ".csv",
    "text/markdown": ".md",
    "text/x-markdown": ".md",
    "text/plain": ".txt",
}
# Links a crawl never follows: assets and files we can't index.
SKIP_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".css", ".js", ".mjs", ".json",
    ".xml", ".zip", ".gz", ".tar", ".rar", ".7z", ".mp3", ".mp4", ".mov", ".avi", ".webm",
    ".woff", ".woff2", ".ttf", ".exe", ".dmg", ".iso", ".pptx", ".xlsx", ".xls", ".doc", ".ppt",
}
MAX_PAGE_BYTES = 5 * 1024 * 1024


# --------------------------------------------------------------------------- #
# URLs
# --------------------------------------------------------------------------- #
def normalize_url(url: str) -> str:
    """Canonical form used as a page's identity: no fragment, lower-case host, no default port."""
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    port = parts.port
    netloc = host if port is None or (scheme, port) in (("http", 80), ("https", 443)) else f"{host}:{port}"
    return urlunsplit((scheme, netloc, parts.path or "/", parts.query, ""))


def crawl_prefix(url: str) -> str:
    """A crawl stays inside the start page's folder: /docs/intro -> /docs/."""
    path = urlsplit(url).path or "/"
    return path if path.endswith("/") else path.rsplit("/", 1)[0] + "/"


def in_scope(link: str, start: str) -> bool:
    link_parts, start_parts = urlsplit(link), urlsplit(start)
    if link_parts.scheme not in ("http", "https"):
        return False
    if (link_parts.hostname or "").lower() != (start_parts.hostname or "").lower():
        return False
    if not (link_parts.path or "/").startswith(crawl_prefix(start)):
        return False
    return PurePosixPath(link_parts.path).suffix.lower() not in SKIP_EXTENSIONS


def extract_links(html: str, base_url: str) -> list[str]:
    try:
        tree = lxml.html.fromstring(html)
    except (lxml.etree.ParserError, ValueError):
        return []
    tree.make_links_absolute(base_url, resolve_base_href=True)
    links = []
    for element in tree.iter("a"):
        href = element.get("href")
        if href and urlsplit(href).scheme in ("http", "https"):
            links.append(normalize_url(href))
    return list(dict.fromkeys(links))


def title_from_url(url: str) -> str:
    path = unquote(urlsplit(url).path).rstrip("/")
    name = PurePosixPath(path).stem if path else ""
    return name or urlsplit(url).hostname or url


# --------------------------------------------------------------------------- #
# HTML -> Markdown
# --------------------------------------------------------------------------- #
# How hard trafilatura works to drop boilerplate: "recall" keeps borderline blocks, "precision"
# drops them, "balanced" is its default. Chosen by eval/README.md (web extraction).
EXTRACTION = "recall"


def html_to_markdown(html: str, url: str, extraction: str = EXTRACTION) -> tuple[str, str]:
    """Return (title, markdown of the main content). Markdown is empty if nothing readable."""
    body = trafilatura.extract(
        html,
        url=url,
        output_format="markdown",
        include_tables=True,
        include_links=False,
        include_images=False,
        include_comments=False,
        favor_recall=extraction == "recall",
        favor_precision=extraction == "precision",
    ) or ""
    metadata = trafilatura.extract_metadata(html, default_url=url)
    title = (metadata.title if metadata and metadata.title else "") or title_from_url(url)
    return title.strip(), body.strip()


def decode_html(fetched: Fetched) -> str:
    charset = "utf-8"
    for part in fetched.headers.get("content-type", "").split(";")[1:]:
        key, _, value = part.strip().partition("=")
        if key.lower() == "charset" and value:
            charset = value.strip('"')
    try:
        return fetched.data.decode(charset, errors="replace")
    except LookupError:
        return fetched.data.decode("utf-8", errors="replace")


# --------------------------------------------------------------------------- #
# Renderer (headless Chrome)
# --------------------------------------------------------------------------- #
class Renderer:
    """Client for apps/renderer. It applies the same private-address rules to every request the page makes."""

    def __init__(self, base_url: str, client: httpx.Client):
        self.base_url = base_url.rstrip("/")
        self.client = client

    def render(self, url: str) -> tuple[str, str]:
        """Return (final URL, rendered HTML)."""
        try:
            response = self.client.post(f"{self.base_url}/render", json={"url": url}, timeout=90)
        except httpx.HTTPError as exc:
            raise FetchError("The page renderer is unavailable") from exc
        payload = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
        if response.status_code != 200:
            raise FetchError(payload.get("error") or f"The page renderer could not load {url}")
        status = payload.get("status") or 200
        if status >= 400:
            raise FetchError(f"{url} returned HTTP {status}")
        return payload.get("url") or url, payload.get("html") or ""


# --------------------------------------------------------------------------- #
# Connector
# --------------------------------------------------------------------------- #
@dataclass
class LoadedPage:
    url: str  # final, normalised
    item: Item
    links: list[str]


class WebConnector(Connector):
    kind = "web"
    label = "Web page or site"
    description = "One page, or every page under a site section. Linked PDFs and Word files are included."

    def __init__(self, client: httpx.Client | None = None, renderer: Renderer | None = None, *, sleep=time.sleep):
        self.client = client or httpx.Client(timeout=app_config.SOURCE_FETCH_TIMEOUT_SECONDS)
        if renderer is None and app_config.RENDERER_URL:
            renderer = Renderer(app_config.RENDERER_URL, self.client)
        self.renderer = renderer
        self.sleep = sleep
        self.allow_private = app_config.SOURCE_ALLOW_PRIVATE_NETWORKS

    def notes(self) -> str | None:
        if self.renderer is None:
            return "Pages are read without a browser, so pages built by JavaScript may come back empty."
        return None

    # -- settings -------------------------------------------------------------
    def normalize_config(self, raw: dict) -> dict:
        url = str(raw.get("url") or "").strip()
        if not url:
            raise SourceError("Enter a URL")
        if "://" not in url:
            url = "https://" + url
        url = normalize_url(url)
        check_url(url, allow_private=self.allow_private)
        crawl = bool(raw.get("crawl"))
        config = {"url": url, "crawl": crawl}
        if crawl:
            try:
                max_pages = int(raw.get("max_pages") or 25)
            except (TypeError, ValueError):
                raise SourceError("max_pages must be a number")
            config["max_pages"] = max(1, min(max_pages, app_config.WEB_CRAWL_MAX_PAGES))
        return config

    def default_name(self, config: dict) -> str:
        parts = urlsplit(config["url"])
        if config.get("crawl"):
            return f"{parts.hostname}{crawl_prefix(config['url'])}"
        return f"{parts.hostname}{parts.path}"

    # -- reading --------------------------------------------------------------
    def items(self, config: dict) -> Iterator[Item]:
        start = config["url"]
        if not config.get("crawl"):
            yield self._load(start).item  # a failure here fails the sync
            return
        yield from self._crawl(start, config.get("max_pages", 25))

    def _crawl(self, start: str, max_pages: int) -> Iterator[Item]:
        robots = self._robots(start)
        queue, queued, loaded = deque([start]), {start}, set()
        while queue and len(loaded) < max_pages:
            url = queue.popleft()
            if robots and not robots.can_fetch(USER_AGENT, url):
                yield SkippedItem(url, title_from_url(url), "Blocked by the site's robots.txt")
                continue
            if loaded:
                self.sleep(app_config.WEB_CRAWL_DELAY_SECONDS)
            try:
                page = self._load(url)
            except FetchError as exc:
                if url == start:
                    raise
                yield SkippedItem(url, title_from_url(url), str(exc))
                continue
            if page.url in loaded:  # a redirect to a page we already have
                continue
            loaded.add(page.url)
            queued.add(page.url)
            yield page.item
            for link in page.links:
                if link not in queued and in_scope(link, start):
                    queued.add(link)
                    queue.append(link)

    def _robots(self, start: str) -> RobotFileParser | None:
        parts = urlsplit(start)
        robots_url = urlunsplit((parts.scheme, parts.netloc, "/robots.txt", "", ""))
        try:
            fetched = fetch(self.client, robots_url, allow_private=self.allow_private, max_bytes=512 * 1024)
        except FetchError:
            return None  # no robots.txt (or unreachable): nothing is disallowed
        parser = RobotFileParser()
        parser.parse(decode_html(fetched).splitlines())
        return parser

    def _load(self, url: str) -> LoadedPage:
        use_renderer = self.renderer is not None
        fetched = fetch(
            self.client,
            url,
            allow_private=self.allow_private,
            max_bytes=max(MAX_PAGE_BYTES, app_config.MAX_UPLOAD_BYTES),
            read_body=lambda content_type: not (use_renderer and content_type in HTML_TYPES),
        )
        final_url = normalize_url(fetched.url)

        if fetched.content_type in HTML_TYPES:
            if use_renderer:
                rendered_url, html = self.renderer.render(final_url)
                final_url = normalize_url(rendered_url)
            else:
                html = decode_html(fetched)
            title, body = html_to_markdown(html, final_url)
            links = extract_links(html, final_url)
            if not body:
                hint = "" if use_renderer else " (it may need JavaScript, which needs the renderer)"
                return LoadedPage(final_url, SkippedItem(final_url, title, f"No readable text on the page{hint}"), links)
            return LoadedPage(final_url, SourceItem(final_url, title, ".md", markdown_document(title, body), final_url), links)

        extension = FILE_TYPES.get(fetched.content_type)
        path_extension = PurePosixPath(urlsplit(final_url).path).suffix.lower()
        if extension is None and path_extension in app_config.ALLOWED_TYPES:
            extension = path_extension  # servers often send files as application/octet-stream
        title = PurePosixPath(fetched.filename).stem if fetched.filename else title_from_url(final_url)
        if extension is None:
            reason = f"Unsupported content type '{fetched.content_type or 'unknown'}'"
            return LoadedPage(final_url, SkippedItem(final_url, title, reason), [])
        if fetched.data is None:  # only HTML bodies are ever left unread
            raise FetchError(f"Could not read {final_url}")
        return LoadedPage(final_url, SourceItem(final_url, title, extension, fetched.data, final_url), [])
