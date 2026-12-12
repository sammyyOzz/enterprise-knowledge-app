"""
Notion: a page (with its sub-pages) or a database (every row is a page).

Needs NOTION_TOKEN, an internal integration's secret. Notion only shows an integration the
pages someone has connected it to (page menu > Connections), sub-pages included.

Pages are rebuilt as Markdown from Notion's blocks. Headings, lists, to-dos, quotes, callouts,
code and tables are kept; images, files and embeds have no text and are dropped. Sub-pages
become documents of their own, so a long wiki isn't one huge document.
"""

import re
import textwrap
import time
from collections import deque
from collections.abc import Iterator

import httpx

from api.core.config import app_config
from api.sources.base import Connector, Item, SkippedItem, SourceError, SourceItem, markdown_document

API = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"
MAX_BLOCK_DEPTH = 4
_ID = re.compile(r"([0-9a-f]{32})|([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.I)


def parse_notion_id(url: str) -> str:
    """The page or database id in a Notion link (the 32 hex digits at the end), dashed form."""
    path = url.strip().split("?")[0].split("#")[0]
    matches = list(_ID.finditer(path))
    if not matches:
        raise SourceError("Couldn't find a page or database id in that Notion link")
    raw = matches[-1].group(0).replace("-", "").lower()
    return f"{raw[:8]}-{raw[8:12]}-{raw[12:16]}-{raw[16:20]}-{raw[20:]}"


def rich_text(parts: list[dict]) -> str:
    return "".join(part.get("plain_text", "") for part in parts or [])


def page_title(page: dict) -> str:
    for prop in (page.get("properties") or {}).values():
        if prop.get("type") == "title":
            return rich_text(prop.get("title")).strip() or "Untitled"
    return rich_text(page.get("title")).strip() or "Untitled"  # databases keep their title here


LIST_KINDS = {"bulleted_list_item", "numbered_list_item", "to_do", "toggle"}
CONTAINER_KINDS = {"table", "column_list", "column", "synced_block", "template"}


def block_to_markdown(block: dict, children: list[str]) -> str | None:
    """One block as Markdown. `children` holds the already-converted Markdown of nested blocks."""
    kind = block.get("type")
    value = block.get(kind) or {}
    text = rich_text(value.get("rich_text"))

    if kind in CONTAINER_KINDS:
        return "\n\n".join(children) or None  # table rows come pre-converted by table_rows()
    if kind in ("heading_1", "heading_2", "heading_3"):
        # Level 1 is the page title, so Notion's headings start one level down.
        line = "#" * (int(kind[-1]) + 1) + " " + text
    elif kind == "paragraph":
        line = text
    elif kind in ("bulleted_list_item", "toggle"):
        line = f"- {text}"
    elif kind == "numbered_list_item":
        line = f"1. {text}"
    elif kind == "to_do":
        line = f"- [{'x' if value.get('checked') else ' '}] {text}"
    elif kind == "quote":
        line = f"> {text}"
    elif kind == "callout":
        line = "> " + " ".join(p for p in ((value.get("icon") or {}).get("emoji"), text) if p)
    elif kind == "code":
        line = f"```{value.get('language', '')}\n{text}\n```"
    elif kind == "equation":
        line = value.get("expression", "")
    elif kind == "divider":
        line = "---"
    else:
        return None  # images, files, embeds, bookmarks; child pages are handled by the caller

    if not children:
        return line
    if kind in LIST_KINDS:
        return line + "\n" + textwrap.indent("\n".join(children), "  ")
    return line + "\n\n" + "\n\n".join(children)


def table_rows(rows: list[dict], has_header: bool) -> list[str]:
    cells = [[rich_text(cell).replace("|", "\\|").replace("\n", " ") for cell in row.get("table_row", {}).get("cells", [])] for row in rows]
    if not cells:
        return []
    width = max(len(row) for row in cells)
    cells = [row + [""] * (width - len(row)) for row in cells]
    header = cells[0] if has_header else [f"Column {i + 1}" for i in range(width)]
    body = cells[1:] if has_header else cells
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * width]
    lines += ["| " + " | ".join(row) + " |" for row in body]
    return lines


class NotionConnector(Connector):
    kind = "notion"
    label = "Notion"
    description = "A Notion page with its sub-pages, or a database."

    def __init__(self, client: httpx.Client | None = None, token: str | None = None, *, sleep=time.sleep):
        self.client = client or httpx.Client(timeout=app_config.SOURCE_FETCH_TIMEOUT_SECONDS)
        self.token = token if token is not None else app_config.NOTION_TOKEN
        self.sleep = sleep

    def available(self) -> bool:
        return bool(self.token)

    def unavailable_reason(self) -> str | None:
        return None if self.token else "Set NOTION_TOKEN on the server to connect Notion."

    def notes(self) -> str | None:
        return "Connect the server's integration to the page first (page menu > Connections)."

    def normalize_config(self, raw: dict) -> dict:
        url = str(raw.get("url") or "").strip()
        if not url:
            raise SourceError("Paste a Notion page or database link")
        return {"url": url, "id": parse_notion_id(url)}

    def default_name(self, config: dict) -> str:
        return "Notion page"

    # -- reading --------------------------------------------------------------
    def items(self, config: dict) -> Iterator[Item]:
        target = config["id"]
        try:
            first = self._get(f"/pages/{target}")
            pages = deque([first])
        except _NotFound:
            try:
                self._get(f"/databases/{target}")
            except _NotFound:
                raise SourceError("Notion page not found. Connect the integration to it (page menu > Connections).")
            pages = deque(self._database_rows(target))

        seen: set[str] = set()
        while pages:
            page = pages.popleft()
            if page["id"] in seen or page.get("archived") or page.get("in_trash"):
                continue
            seen.add(page["id"])
            title = page_title(page)
            try:
                lines, child_pages = self._blocks(page["id"], depth=0)
            except SourceError as exc:
                yield SkippedItem(page["id"], title, str(exc))
                continue
            for child_id in child_pages:
                try:
                    pages.append(self._get(f"/pages/{child_id}"))
                except SourceError as exc:
                    yield SkippedItem(child_id, "Sub-page", str(exc))
            body = "\n\n".join(line for line in lines if line.strip())
            if not body.strip():
                yield SkippedItem(page["id"], title, "Page has no text")
                continue
            yield SourceItem(page["id"], title, ".md", markdown_document(title, body), page.get("url"))

    def _database_rows(self, database_id: str) -> list[dict]:
        rows, cursor = [], None
        while True:
            body = {"page_size": 100, **({"start_cursor": cursor} if cursor else {})}
            result = self._call("POST", f"/databases/{database_id}/query", json=body)
            rows += result.get("results", [])
            cursor = result.get("next_cursor")
            if not result.get("has_more") or not cursor:
                return rows

    def _children(self, block_id: str) -> list[dict]:
        blocks, cursor = [], None
        while True:
            params = {"page_size": 100, **({"start_cursor": cursor} if cursor else {})}
            result = self._call("GET", f"/blocks/{block_id}/children", params=params)
            blocks += result.get("results", [])
            cursor = result.get("next_cursor")
            if not result.get("has_more") or not cursor:
                return blocks

    def _blocks(self, block_id: str, depth: int) -> tuple[list[str], list[str]]:
        """Markdown lines for a block's children, and the ids of sub-pages found among them."""
        lines, child_pages = [], []
        for block in self._children(block_id):
            if block.get("type") == "child_page":
                child_pages.append(block["id"])
                continue
            children: list[str] = []
            if block.get("has_children") and depth + 1 < MAX_BLOCK_DEPTH:
                if block.get("type") == "table":
                    rows = self._children(block["id"])
                    children = ["\n".join(table_rows(rows, (block.get("table") or {}).get("has_column_header", False)))]
                else:
                    children, nested_pages = self._blocks(block["id"], depth + 1)
                    child_pages += nested_pages
            line = block_to_markdown(block, [c for c in children if c.strip()])
            if line is not None:
                lines.append(line)
        return lines, child_pages

    # -- HTTP -----------------------------------------------------------------
    def _get(self, path: str) -> dict:
        return self._call("GET", path)

    def _call(self, method: str, path: str, **kwargs) -> dict:
        headers = {"Authorization": f"Bearer {self.token}", "Notion-Version": NOTION_VERSION}
        for attempt in range(4):
            try:
                response = self.client.request(method, API + path, headers=headers, **kwargs)
            except httpx.HTTPError as exc:
                raise SourceError("Notion is unavailable") from exc
            if response.status_code == 429 and attempt < 3:  # Notion allows ~3 requests a second
                self.sleep(float(response.headers.get("retry-after", "1") or 1))
                continue
            break
        if response.status_code == 404:
            raise _NotFound()
        if response.status_code == 401:
            raise SourceError("Notion rejected the token. Check NOTION_TOKEN.")
        if response.status_code >= 400:
            raise SourceError(f"Notion returned HTTP {response.status_code}")
        return response.json()


class _NotFound(SourceError):
    def __init__(self):
        super().__init__("Not found in Notion. Connect the integration to the page.")
