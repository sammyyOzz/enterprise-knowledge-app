"""Connected sources: URL safety, the four connectors (HTTP mocked) and sync bookkeeping."""

import json

import httpx
import pytest

from api.sources import net
from api.sources.base import SkippedItem, SourceError, SourceItem, markdown_document
from api.sources.confluence import ConfluenceConnector, storage_to_markdown
from api.sources.google_drive import GoogleDriveConnector, parse_drive_url
from api.sources.notion import NotionConnector, parse_notion_id
from api.sources.web import WebConnector, extract_links, html_to_markdown, in_scope, normalize_url

PUBLIC = {"example.com": ["93.184.215.14"], "docs.google.com": ["142.250.1.1"], "www.googleapis.com": ["142.250.1.2"]}


@pytest.fixture(autouse=True)
def fake_dns(monkeypatch):
    hosts = {**PUBLIC, "intranet.example.com": ["10.0.0.5"], "rebind.example.com": ["93.184.215.15", "127.0.0.1"]}

    def resolve(host):
        if host in hosts:
            return hosts[host]
        if host.replace(".", "").isdigit() or ":" in host:
            return [host]
        raise net.FetchError(f"Could not resolve {host}")

    monkeypatch.setattr(net, "resolve", resolve)


def client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def html_page(title: str, body: str, links: str = "") -> str:
    return f"""<html><head><title>{title} | Acme Intranet</title></head><body>
    <nav><a href="/">Home</a> <a href="/hr/">HR</a> <a href="/it/">IT</a> Search the intranet</nav>
    <main><h1>{title}</h1>{body}{links}</main>
    <footer>Copyright 2026 Acme Ltd. Privacy notice. Cookie settings. Contact the web team.</footer>
    </body></html>"""


# --------------------------------------------------------------------------- #
# URL safety
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://10.1.2.3/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]:8000/",
        "http://[::ffff:127.0.0.1]/",
        "http://100.64.0.1/",
        "http://intranet.example.com/",
        "http://rebind.example.com/",  # one private answer is enough to refuse
    ],
)
def test_private_and_local_addresses_are_refused(url):
    with pytest.raises(net.FetchError, match="private or local"):
        net.check_url(url, allow_private=False)


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/x", "gopher://example.com/"])
def test_only_http_urls_are_allowed(url):
    with pytest.raises(net.FetchError, match="Only http"):
        net.check_url(url, allow_private=False)


def test_urls_with_credentials_are_refused():
    with pytest.raises(net.FetchError, match="user name or password"):
        net.check_url("https://user:pw@example.com/", allow_private=False)


def test_private_addresses_are_allowed_only_when_the_deployment_opts_in():
    assert net.check_url("http://intranet.example.com/", allow_private=True)
    assert net.check_url("https://example.com/page", allow_private=False)


def test_a_redirect_to_a_private_address_is_refused():
    def handler(request):
        if request.url.host == "example.com":
            return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data/"})
        raise AssertionError("the private address must never be requested")

    with pytest.raises(net.FetchError, match="private or local"):
        net.fetch(client(handler), "https://example.com/go", allow_private=False, max_bytes=1000)


def test_fetch_follows_public_redirects_and_caps_the_size():
    def handler(request):
        if request.url.path == "/old":
            return httpx.Response(301, headers={"location": "/new"})
        return httpx.Response(200, headers={"content-type": "text/plain"}, content=b"x" * 2000)

    with pytest.raises(net.FetchError, match="larger than"):
        net.fetch(client(handler), "https://example.com/old", allow_private=False, max_bytes=1000)
    fetched = net.fetch(client(handler), "https://example.com/old", allow_private=False, max_bytes=5000)
    assert fetched.url == "https://example.com/new" and fetched.content_type == "text/plain"


# --------------------------------------------------------------------------- #
# Web
# --------------------------------------------------------------------------- #
def test_html_to_markdown_keeps_the_content_and_drops_navigation_and_footer():
    title, body = html_to_markdown(
        html_page(
            "Leave Policy",
            "<p>Employees receive 25 days of annual leave per calendar year, accrued monthly.</p>"
            "<h2>Carry-over</h2><p>Up to 5 unused days may be carried into the next year.</p>"
            "<table><tr><th>Band</th><th>Days</th></tr><tr><td>A</td><td>25</td></tr></table>",
        ),
        "https://example.com/hr/leave",
    )
    assert title == "Leave Policy"
    assert "## Carry-over" in body and "| A | 25 |" in body.replace("  ", " ")
    assert "Cookie settings" not in body and "Search the intranet" not in body


def test_document_names_stay_readable():
    from api.sources.base import document_name
    from api.utils.file import sanitize_filename

    assert sanitize_filename(document_name("Billing Operations: GPO", ".md")) == "Billing Operations - GPO.md"
    assert sanitize_filename(document_name("Yao Chew\u2019s README", ".md")) == "Yao Chew's README.md"
    assert sanitize_filename(document_name("Finance / FP&A (2026)", ".md")) == "Finance - FP&A (2026).md"


def test_markdown_document_adds_the_title_heading_once():
    assert markdown_document("Leave", "Some text").startswith(b"# Leave\n\nSome text")
    assert markdown_document("Leave", "# Leave\n\nSome text").count(b"# Leave") == 1


def test_crawl_scope_is_the_start_pages_folder_on_the_same_host():
    start = "https://example.com/docs/intro"
    assert in_scope("https://example.com/docs/setup", start)
    assert in_scope("https://example.com/docs/guide/a", start)
    assert not in_scope("https://example.com/blog/post", start)
    assert not in_scope("https://other.com/docs/setup", start)
    assert not in_scope("https://example.com/docs/logo.png", start)


def test_links_are_made_absolute_and_lose_their_fragments():
    links = extract_links('<a href="b#top">b</a><a href="/c?x=1">c</a><a href="mailto:a@b.c">m</a>', "https://Example.com/a/")
    assert links == ["https://example.com/a/b", "https://example.com/c?x=1"]
    assert normalize_url("HTTPS://Example.com:443") == "https://example.com/"


def site(pages: dict, robots: str | None = None, requests: list | None = None):
    def handler(request):
        if requests is not None:
            requests.append(str(request.url))
        path = request.url.path
        if path == "/robots.txt":
            return httpx.Response(200, text=robots) if robots else httpx.Response(404)
        if path not in pages:
            return httpx.Response(404)
        content_type, content = pages[path]
        return httpx.Response(200, headers={"content-type": content_type}, content=content)

    return client(handler)


def test_a_crawl_follows_links_in_scope_respects_robots_and_fetches_linked_files():
    links = '<a href="/docs/setup">Setup</a> <a href="/docs/private/x">Private</a> <a href="/blog/">Blog</a> <a href="/docs/handbook.pdf">PDF</a>'
    pages = {
        "/docs/": ("text/html", html_page("Docs home", "<p>Welcome to the documentation for the platform.</p>", links).encode()),
        "/docs/setup": ("text/html; charset=utf-8", html_page("Setup", "<p>Install the agent, then restart the service.</p>").encode()),
        "/docs/private/x": ("text/html", html_page("Secret", "<p>Should not be read.</p>").encode()),
        "/docs/handbook.pdf": ("application/pdf", b"%PDF-1.4 fake"),
        "/blog/": ("text/html", html_page("Blog", "<p>Out of scope.</p>").encode()),
    }
    requested: list = []
    connector = WebConnector(site(pages, "User-agent: *\nDisallow: /docs/private/", requested), renderer=None, sleep=lambda s: None)
    items = list(connector.items({"url": "https://example.com/docs/", "crawl": True, "max_pages": 10}))

    loaded = {i.external_id: i for i in items if isinstance(i, SourceItem)}
    assert set(loaded) == {"https://example.com/docs/", "https://example.com/docs/setup", "https://example.com/docs/handbook.pdf"}
    assert loaded["https://example.com/docs/handbook.pdf"].extension == ".pdf"
    assert loaded["https://example.com/docs/setup"].data.startswith(b"# Setup")
    assert [i.reason for i in items if isinstance(i, SkippedItem)] == ["Blocked by the site's robots.txt"]
    assert not any("/blog" in url or "/private" in url for url in requested)


def test_a_crawl_stops_at_max_pages():
    links = "".join(f'<a href="/p{i}">p{i}</a>' for i in range(10))
    pages = {"/": ("text/html", html_page("Home", "<p>Index of every page on the site.</p>", links).encode())}
    pages |= {f"/p{i}": ("text/html", html_page(f"Page {i}", f"<p>Content of page number {i}.</p>").encode()) for i in range(10)}
    connector = WebConnector(site(pages), renderer=None, sleep=lambda s: None)
    items = list(connector.items({"url": "https://example.com/", "crawl": True, "max_pages": 3}))
    assert len([i for i in items if isinstance(i, SourceItem)]) == 3


def test_a_page_without_readable_text_is_skipped_with_a_hint_about_javascript():
    pages = {"/app": ("text/html", b"<html><body><div id='root'></div><script src='/app.js'></script></body></html>")}
    items = list(WebConnector(site(pages), renderer=None).items({"url": "https://example.com/app", "crawl": False}))
    assert isinstance(items[0], SkippedItem) and "JavaScript" in items[0].reason


def test_html_is_loaded_through_the_renderer_when_one_is_configured():
    class FakeRenderer:
        def __init__(self):
            self.calls = []

        def render(self, url):
            self.calls.append(url)
            return url, html_page("Dashboard", "<p>Rendered by the browser: 42 open tickets this week.</p>")

    renderer = FakeRenderer()
    pages = {"/app": ("text/html", b"<html><body><div id='root'></div></body></html>")}
    items = list(WebConnector(site(pages), renderer=renderer).items({"url": "https://example.com/app"}))
    assert renderer.calls == ["https://example.com/app"]
    assert b"42 open tickets" in items[0].data


def test_web_settings_are_validated_when_the_source_is_added():
    connector = WebConnector(site({}), renderer=None)
    assert connector.normalize_config({"url": "example.com/docs"}) == {"url": "https://example.com/docs", "crawl": False}
    assert connector.normalize_config({"url": "https://example.com/", "crawl": True, "max_pages": 5000})["max_pages"] == 100
    with pytest.raises(SourceError, match="private or local"):
        connector.normalize_config({"url": "http://intranet.example.com/wiki"})


# --------------------------------------------------------------------------- #
# Google Drive
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://drive.google.com/drive/folders/1AbCdEfGhIjKlMn?usp=sharing", {"id": "1AbCdEfGhIjKlMn", "type": "folder"}),
        ("https://drive.google.com/drive/u/0/folders/1AbCdEfGhIjKlMn", {"id": "1AbCdEfGhIjKlMn", "type": "folder"}),
        ("https://docs.google.com/document/d/1DocIdDocIdDoc/edit", {"id": "1DocIdDocIdDoc", "type": "application/vnd.google-apps.document"}),
        ("https://docs.google.com/spreadsheets/d/1SheetIdSheetId/edit#gid=0", {"id": "1SheetIdSheetId", "type": "application/vnd.google-apps.spreadsheet"}),
        ("https://drive.google.com/file/d/1FileIdFileId/view", {"id": "1FileIdFileId", "type": "file"}),
        ("https://drive.google.com/open?id=1FileIdFileId", {"id": "1FileIdFileId", "type": "file"}),
    ],
)
def test_drive_links_are_parsed(url, expected):
    assert parse_drive_url(url) == expected


def test_drive_folders_need_a_service_account():
    connector = GoogleDriveConnector(client(lambda r: httpx.Response(500)))
    connector._key_file = ""
    with pytest.raises(SourceError, match="service account"):
        connector.normalize_config({"url": "https://drive.google.com/drive/folders/1AbCdEfGhIjKlMn"})


def test_a_public_google_doc_is_exported_as_docx_with_its_title():
    def handler(request):
        assert request.url.path == "/document/d/1DocIdDocIdDoc/export"
        return httpx.Response(200, headers={
            "content-type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "content-disposition": "attachment; filename=\"Travel Policy.docx\"; filename*=UTF-8''Travel%20Policy.docx",
        }, content=b"PK\x03\x04docx")

    connector = GoogleDriveConnector(client(handler))
    connector._key_file = ""
    config = connector.normalize_config({"url": "https://docs.google.com/document/d/1DocIdDocIdDoc/edit"})
    [item] = list(connector.items(config))
    assert (item.title, item.extension, item.url) == ("Travel Policy", ".docx", "https://docs.google.com/document/d/1DocIdDocIdDoc/edit")


def test_a_private_google_doc_gives_a_clear_error_instead_of_indexing_the_sign_in_page():
    connector = GoogleDriveConnector(client(lambda r: httpx.Response(200, headers={"content-type": "text/html"}, text="<html>Sign in</html>")))
    connector._key_file = ""
    with pytest.raises(SourceError, match="isn't shared publicly"):
        list(connector.items({"id": "1DocIdDocIdDoc", "type": "application/vnd.google-apps.document"}))


def test_a_drive_folder_is_walked_and_google_files_are_exported():
    files = {
        "root": [
            {"id": "doc1", "name": "Handbook", "mimeType": "application/vnd.google-apps.document"},
            {"id": "sub", "name": "Finance", "mimeType": "application/vnd.google-apps.folder"},
            {"id": "img", "name": "logo.png", "mimeType": "image/png"},
        ],
        "sub": [
            {"id": "sheet1", "name": "Budget", "mimeType": "application/vnd.google-apps.spreadsheet"},
            {"id": "pdf1", "name": "Audit.pdf", "mimeType": "application/pdf", "size": "10"},
        ],
    }

    def handler(request):
        assert request.headers["authorization"] == "Bearer test-token"
        path, params = request.url.path, request.url.params
        if path == "/drive/v3/files/root":
            return httpx.Response(200, json={"id": "root", "name": "Team", "mimeType": "application/vnd.google-apps.folder"})
        if path == "/drive/v3/files":
            parent = params["q"].split("'")[1]
            return httpx.Response(200, json={"files": files[parent]})
        if path.endswith("/export"):
            return httpx.Response(200, content=f"export:{params['mimeType']}".encode())
        if params.get("alt") == "media":
            return httpx.Response(200, content=b"%PDF-1.4 audit")
        return httpx.Response(404)

    connector = GoogleDriveConnector(client(handler), token_provider=lambda: "test-token")
    items = list(connector.items({"id": "root", "type": "folder"}))
    summary = [(i.title, getattr(i, "extension", None) or i.reason) for i in items]
    assert summary == [
        ("Handbook", ".docx"),
        ("Budget", ".csv"),
        ("Audit", ".pdf"),
        ("logo.png", "Unsupported file type"),
    ]
    assert next(i for i in items if i.title == "Budget").data == b"export:text/csv"


# --------------------------------------------------------------------------- #
# Notion
# --------------------------------------------------------------------------- #
def test_notion_ids_are_found_in_links():
    assert parse_notion_id("https://www.notion.so/acme/Onboarding-Guide-0123456789abcdef0123456789abcdef?pvs=4") == "01234567-89ab-cdef-0123-456789abcdef"
    with pytest.raises(SourceError):
        parse_notion_id("https://www.notion.so/acme/no-id-here")


def rt(text):
    return [{"plain_text": text}]


def test_a_notion_page_becomes_markdown_and_its_sub_pages_become_their_own_documents():
    page_id, child_id = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
    pages = {
        page_id: {"id": page_id, "url": "https://notion.so/p1", "properties": {"title": {"type": "title", "title": rt("Onboarding")}}},
        child_id: {"id": child_id, "url": "https://notion.so/p2", "properties": {"Name": {"type": "title", "title": rt("IT setup")}}},
    }
    children = {
        page_id: [
            {"id": "b1", "type": "heading_1", "heading_1": {"rich_text": rt("First week")}},
            {"id": "b2", "type": "bulleted_list_item", "has_children": True, "bulleted_list_item": {"rich_text": rt("Meet your buddy")}},
            {"id": "b3", "type": "to_do", "to_do": {"rich_text": rt("Sign the contract"), "checked": True}},
            {"id": "b4", "type": "table", "has_children": True, "table": {"has_column_header": True}},
            {"id": "b5", "type": "image", "image": {}},
            {"id": child_id, "type": "child_page", "child_page": {"title": "IT setup"}},
        ],
        "b2": [{"id": "b2a", "type": "bulleted_list_item", "bulleted_list_item": {"rich_text": rt("Lunch on day one")}}],
        "b4": [
            {"type": "table_row", "table_row": {"cells": [rt("Day"), rt("Task")]}},
            {"type": "table_row", "table_row": {"cells": [rt("Mon"), rt("Laptop")]}},
        ],
        child_id: [{"id": "c1", "type": "paragraph", "paragraph": {"rich_text": rt("Collect your laptop from the IT desk.")}}],
    }

    def handler(request):
        assert request.headers["notion-version"]
        path = request.url.path.removeprefix("/v1")
        if path.startswith("/pages/"):
            return httpx.Response(200, json=pages[path.split("/")[2]])
        if path.startswith("/blocks/"):
            return httpx.Response(200, json={"results": children.get(path.split("/")[2], []), "has_more": False})
        return httpx.Response(404)

    connector = NotionConnector(client(handler), token="secret")
    items = list(connector.items({"id": page_id}))
    assert [i.title for i in items] == ["Onboarding", "IT setup"]
    text = items[0].data.decode()
    assert text.startswith("# Onboarding")
    assert "## First week" in text
    assert "- Meet your buddy\n  - Lunch on day one" in text
    assert "- [x] Sign the contract" in text
    assert "| Day | Task |\n|---|---|\n| Mon | Laptop |" in text


def test_a_notion_database_brings_in_every_row():
    db_id = "33333333-3333-3333-3333-333333333333"
    rows = [
        {"id": f"row{i}", "url": f"https://notion.so/r{i}", "properties": {"Name": {"type": "title", "title": rt(f"FAQ {i}")}}}
        for i in range(3)
    ]

    def handler(request):
        path = request.url.path.removeprefix("/v1")
        if path == f"/pages/{db_id}":
            return httpx.Response(404, json={})
        if path == f"/databases/{db_id}":
            return httpx.Response(200, json={"id": db_id})
        if path == f"/databases/{db_id}/query":
            body = json.loads(request.content)
            start = int(body.get("start_cursor", 0))
            return httpx.Response(200, json={"results": rows[start:start + 2], "has_more": start + 2 < 3, "next_cursor": str(start + 2)})
        if path.startswith("/blocks/"):
            return httpx.Response(200, json={"results": [{"type": "paragraph", "paragraph": {"rich_text": rt("Answer text.")}}], "has_more": False})
        return httpx.Response(404)

    items = list(NotionConnector(client(handler), token="secret").items({"id": db_id}))
    assert [i.title for i in items] == ["FAQ 0", "FAQ 1", "FAQ 2"]


# --------------------------------------------------------------------------- #
# Confluence
# --------------------------------------------------------------------------- #
def confluence(handler=None):
    return ConfluenceConnector(
        client(handler or (lambda r: httpx.Response(404))),
        base_url="https://acme.atlassian.net", email="bot@acme.test", token="t",
    )


def test_confluence_links_must_be_on_the_configured_site():
    connector = confluence()
    assert connector.normalize_config({"url": "https://acme.atlassian.net/wiki/spaces/HR/overview"})["space"] == "HR"
    page = connector.normalize_config({"url": "https://acme.atlassian.net/wiki/spaces/HR/pages/123456/Leave+Policy"})
    assert (page["space"], page["page_id"]) == ("HR", "123456")
    with pytest.raises(SourceError, match="Only links on acme.atlassian.net"):
        connector.normalize_config({"url": "https://evil.example.com/wiki/spaces/HR/pages/1/x"})


def test_confluence_storage_format_becomes_markdown_without_macro_parameters():
    storage = (
        "<h2>Expenses</h2><p>Claims over <strong>$500</strong> need approval.</p>"
        '<ac:structured-macro ac:name="code"><ac:parameter ac:name="language">python</ac:parameter>'
        "<ac:plain-text-body><![CDATA[print('hi')]]></ac:plain-text-body></ac:structured-macro>"
        "<table><tbody><tr><th>Level</th><th>Limit</th></tr><tr><td>Manager</td><td>$2,500</td></tr></tbody></table>"
    )
    markdown = storage_to_markdown(storage)
    assert "## Expenses" in markdown and "**$500**" in markdown
    assert "| Manager | $2,500 |" in markdown
    assert "python" not in markdown


def test_a_confluence_space_is_read_page_by_page():
    def handler(request):
        assert request.headers["authorization"].startswith("Basic ")
        path = request.url.path
        if path == "/wiki/api/v2/spaces":
            return httpx.Response(200, json={"results": [{"id": "99", "key": "HR"}]})
        if path == "/wiki/api/v2/spaces/99/pages" and "cursor" not in str(request.url):
            return httpx.Response(200, json={
                "results": [{"id": "1", "title": "Leave", "body": {"storage": {"value": "<p>25 days a year.</p>"}}, "_links": {"webui": "/spaces/HR/pages/1"}}],
                "_links": {"next": "/wiki/api/v2/spaces/99/pages?cursor=abc"},
            })
        if path == "/wiki/api/v2/spaces/99/pages":
            return httpx.Response(200, json={"results": [{"id": "2", "title": "Empty", "body": {"storage": {"value": ""}}}], "_links": {}})
        return httpx.Response(404)

    items = list(confluence(handler).items({"space": "HR"}))
    assert isinstance(items[0], SourceItem) and items[0].url == "https://acme.atlassian.net/wiki/spaces/HR/pages/1"
    assert items[0].data == b"# Leave\n\n25 days a year.\n"
    assert isinstance(items[1], SkippedItem) and items[1].reason == "Page has no text"
