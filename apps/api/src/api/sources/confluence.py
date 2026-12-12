"""
Confluence Cloud: a whole space, or one page with the pages under it.

Needs CONFLUENCE_BASE_URL, CONFLUENCE_EMAIL and CONFLUENCE_API_TOKEN. Credentials are only
ever sent to CONFLUENCE_BASE_URL, so links to any other site are refused.

Pages come in Confluence's storage format (XHTML with macros) and are converted to Markdown.
Macro parameters (a code block's language, a panel's colour) are removed so they aren't
indexed as text; the macro bodies are kept.
"""

import re
from collections import deque
from collections.abc import Iterator
from urllib.parse import parse_qs, urlsplit

import httpx
from bs4 import BeautifulSoup
from markdownify import markdownify

from api.core.config import app_config
from api.sources.base import Connector, Item, SkippedItem, SourceError, SourceItem, markdown_document

_PAGE_PATH = re.compile(r"/wiki/spaces/([^/]+)/pages/(\d+)")
_SPACE_PATH = re.compile(r"/wiki/spaces/([^/]+)")


def storage_to_markdown(storage: str) -> str:
    soup = BeautifulSoup(storage or "", "html.parser")
    for tag in soup.find_all(["ac:parameter", "ac:placeholder", "ri:attachment", "ac:image"]):
        tag.decompose()
    text = markdownify(str(soup), heading_style="ATX", bullets="-", strip=["a", "img"])
    return re.sub(r"\n{3,}", "\n\n", text).strip()


class ConfluenceConnector(Connector):
    kind = "confluence"
    label = "Confluence"
    description = "A Confluence space, or a page with the pages under it."

    def __init__(self, client: httpx.Client | None = None, *, base_url=None, email=None, token=None):
        self.client = client or httpx.Client(timeout=app_config.SOURCE_FETCH_TIMEOUT_SECONDS)
        self.base_url = (base_url if base_url is not None else app_config.CONFLUENCE_BASE_URL).rstrip("/")
        self.email = email if email is not None else app_config.CONFLUENCE_EMAIL
        self.token = token if token is not None else app_config.CONFLUENCE_API_TOKEN

    def available(self) -> bool:
        return bool(self.base_url and self.email and self.token)

    def unavailable_reason(self) -> str | None:
        if self.available():
            return None
        return "Set CONFLUENCE_BASE_URL, CONFLUENCE_EMAIL and CONFLUENCE_API_TOKEN on the server."

    def normalize_config(self, raw: dict) -> dict:
        url = str(raw.get("url") or "").strip()
        if not url:
            raise SourceError("Paste a Confluence space or page link")
        parts = urlsplit(url if "://" in url else "https://" + url)
        if (parts.hostname or "").lower() != (urlsplit(self.base_url).hostname or "").lower():
            raise SourceError(f"Only links on {urlsplit(self.base_url).hostname} can be added")
        page = _PAGE_PATH.search(parts.path)
        if page:
            return {"url": url, "space": page.group(1), "page_id": page.group(2)}
        page_id = parse_qs(parts.query).get("pageId")
        if page_id:
            return {"url": url, "page_id": page_id[0]}
        space = _SPACE_PATH.search(parts.path)
        if space:
            return {"url": url, "space": space.group(1)}
        raise SourceError("Couldn't find a space or page in that Confluence link")

    def default_name(self, config: dict) -> str:
        return f"Confluence page {config['page_id']}" if config.get("page_id") else f"Confluence space {config['space']}"

    # -- reading --------------------------------------------------------------
    def items(self, config: dict) -> Iterator[Item]:
        if config.get("page_id"):
            yield from self._page_tree(config["page_id"])
        else:
            yield from self._space(config["space"])

    def _space(self, key: str) -> Iterator[Item]:
        spaces = self._get("/wiki/api/v2/spaces", {"keys": key}).get("results", [])
        if not spaces:
            raise SourceError(f"Space {key} not found, or the account can't see it")
        path, params = f"/wiki/api/v2/spaces/{spaces[0]['id']}/pages", {"body-format": "storage", "limit": 50}
        while path:
            result = self._get(path, params)
            for page in result.get("results", []):
                yield self._item(page)
            path, params = (result.get("_links") or {}).get("next"), None  # next link carries the cursor

    def _page_tree(self, root_id: str) -> Iterator[Item]:
        queue, seen = deque([root_id]), set()
        while queue:
            page_id = queue.popleft()
            if page_id in seen:
                continue
            seen.add(page_id)
            try:
                page = self._get(f"/wiki/api/v2/pages/{page_id}", {"body-format": "storage"})
            except SourceError as exc:
                if page_id == root_id:
                    raise
                yield SkippedItem(page_id, f"Page {page_id}", str(exc))
                continue
            yield self._item(page)
            path, params = f"/wiki/api/v2/pages/{page_id}/children", {"limit": 50}
            while path:
                result = self._get(path, params)
                queue.extend(child["id"] for child in result.get("results", []))
                path, params = (result.get("_links") or {}).get("next"), None

    def _item(self, page: dict) -> Item:
        title = page.get("title") or f"Page {page['id']}"
        storage = ((page.get("body") or {}).get("storage") or {}).get("value", "")
        body = storage_to_markdown(storage)
        if not body:
            return SkippedItem(page["id"], title, "Page has no text")
        webui = (page.get("_links") or {}).get("webui")
        link = f"{self.base_url}/wiki{webui}" if webui else None
        return SourceItem(page["id"], title, ".md", markdown_document(title, body), link)

    def _get(self, path: str, params: dict | None) -> dict:
        try:
            response = self.client.get(self.base_url + path, params=params, auth=(self.email, self.token))
        except httpx.HTTPError as exc:
            raise SourceError("Confluence is unavailable") from exc
        if response.status_code in (401, 403):
            raise SourceError("Confluence refused access. Check the email and API token.")
        if response.status_code == 404:
            raise SourceError("Not found in Confluence")
        if response.status_code >= 400:
            raise SourceError(f"Confluence returned HTTP {response.status_code}")
        return response.json()
