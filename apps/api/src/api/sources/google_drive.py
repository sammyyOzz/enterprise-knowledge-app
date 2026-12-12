"""
Google Drive: a folder (with sub-folders) or a single file, including Docs, Sheets and Slides.

Google's own formats are exported to formats the parsers already read:
  Docs   -> DOCX  (keeps headings, so citations show the section)
  Sheets -> CSV   (Google exports only the FIRST sheet of a spreadsheet as CSV)
  Slides -> PDF   (one page per slide, so citations show the slide number)
Uploaded PDF, DOCX, CSV, Markdown and text files are downloaded as they are.

Access: with GOOGLE_SERVICE_ACCOUNT_FILE set, anything shared with the service account's email
can be read through the Drive API, folders included. Without it, a single Doc, Sheet or Slides
file shared as "anyone with the link" can still be added through Google's public export links.
"""

import re
from collections.abc import Iterator
from pathlib import PurePosixPath
from urllib.parse import parse_qs, urlsplit

import httpx

from api.core.config import app_config
from api.sources.base import Connector, Item, SkippedItem, SourceError, SourceItem
from api.sources.net import HTML_TYPES, FetchError, fetch

API = "https://www.googleapis.com/drive/v3"
FOLDER = "application/vnd.google-apps.folder"
SHORTCUT = "application/vnd.google-apps.shortcut"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
# Google format -> (export MIME type, extension, public export path)
EXPORTS = {
    "application/vnd.google-apps.document": (DOCX, ".docx", "https://docs.google.com/document/d/{id}/export?format=docx"),
    "application/vnd.google-apps.spreadsheet": ("text/csv", ".csv", "https://docs.google.com/spreadsheets/d/{id}/export?format=csv"),
    "application/vnd.google-apps.presentation": ("application/pdf", ".pdf", "https://docs.google.com/presentation/d/{id}/export/pdf"),
}
# URL path segment -> Google format, for links to a single file
URL_KINDS = {
    "document": "application/vnd.google-apps.document",
    "spreadsheets": "application/vnd.google-apps.spreadsheet",
    "presentation": "application/vnd.google-apps.presentation",
}
MAX_FOLDER_DEPTH = 5
FILE_FIELDS = "id,name,mimeType,webViewLink,size,shortcutDetails"

_ID = re.compile(r"^[\w-]{10,}$")


def parse_drive_url(url: str) -> dict:
    """Return {"id", "type"} where type is "folder", a Google format, or "file" (unknown yet)."""
    url = url.strip()
    if _ID.match(url):
        return {"id": url, "type": "file"}
    parts = urlsplit(url if "://" in url else "https://" + url)
    host = (parts.hostname or "").lower()
    if host not in ("drive.google.com", "docs.google.com"):
        raise SourceError("Enter a Google Drive, Docs, Sheets or Slides link")
    segments = [s for s in parts.path.split("/") if s]
    if "folders" in segments and segments.index("folders") + 1 < len(segments):
        return {"id": segments[segments.index("folders") + 1], "type": "folder"}
    if "d" in segments and segments.index("d") + 1 < len(segments):
        file_id = segments[segments.index("d") + 1]
        kind = URL_KINDS.get(segments[0]) if segments else None
        return {"id": file_id, "type": kind or "file"}
    query_id = parse_qs(parts.query).get("id")
    if query_id:
        return {"id": query_id[0], "type": "file"}
    raise SourceError("Couldn't find a file or folder id in that link")


class GoogleDriveConnector(Connector):
    kind = "google_drive"
    label = "Google Drive"
    description = "A Drive folder or a single Doc, Sheet, Slides deck or file."

    def __init__(self, client: httpx.Client | None = None, token_provider=None):
        self.client = client or httpx.Client(timeout=app_config.SOURCE_FETCH_TIMEOUT_SECONDS)
        self._token_provider = token_provider
        self._key_file = "" if token_provider else app_config.GOOGLE_SERVICE_ACCOUNT_FILE

    @property
    def has_api_access(self) -> bool:
        return bool(self._token_provider or self._key_file)

    def notes(self) -> str | None:
        sheets = "Sheets bring in their first tab only."
        if self.has_api_access:
            return f"Share the folder or file with the server's service account. {sheets}"
        return f"Only single Docs, Sheets and Slides shared as 'anyone with the link' (no service account is set up). {sheets}"

    def normalize_config(self, raw: dict) -> dict:
        url = str(raw.get("url") or "").strip()
        if not url:
            raise SourceError("Paste a Google Drive link")
        target = parse_drive_url(url)
        if not self.has_api_access:
            if target["type"] == "folder":
                raise SourceError(
                    "Folders need a Google service account (GOOGLE_SERVICE_ACCOUNT_FILE). "
                    "Without one, add single Docs, Sheets or Slides shared as 'anyone with the link'."
                )
            if target["type"] not in EXPORTS:
                raise SourceError(
                    "Without a Google service account, only Docs, Sheets and Slides links "
                    "shared as 'anyone with the link' can be added."
                )
        return {"url": url, **target}

    def default_name(self, config: dict) -> str:
        return "Google Drive folder" if config["type"] == "folder" else "Google Drive file"

    # -- reading --------------------------------------------------------------
    def items(self, config: dict) -> Iterator[Item]:
        if not self.has_api_access:
            yield self._public_file(config["id"], config["type"])
            return
        root = self._api_get(f"{API}/files/{config['id']}", {"fields": FILE_FIELDS, "supportsAllDrives": "true"})
        if root["mimeType"] == FOLDER:
            yield from self._walk(root["id"], depth=0, seen=set())
        else:
            yield self._file(root)

    def _walk(self, folder_id: str, depth: int, seen: set[str]) -> Iterator[Item]:
        if folder_id in seen:
            return  # shortcuts can make cycles
        seen.add(folder_id)
        token = None
        while True:
            params = {
                "q": f"'{folder_id}' in parents and trashed = false",
                "fields": f"nextPageToken,files({FILE_FIELDS})",
                "pageSize": "100",
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
                "orderBy": "folder,name",
            }
            if token:
                params["pageToken"] = token
            page = self._api_get(f"{API}/files", params)
            for entry in page.get("files", []):
                if entry["mimeType"] == SHORTCUT and entry.get("shortcutDetails"):
                    details = entry["shortcutDetails"]
                    entry = {**entry, "id": details["targetId"], "mimeType": details["targetMimeType"]}
                if entry["mimeType"] == FOLDER:
                    if depth + 1 >= MAX_FOLDER_DEPTH:
                        yield SkippedItem(entry["id"], entry["name"], f"Folder is more than {MAX_FOLDER_DEPTH} levels deep")
                    else:
                        yield from self._walk(entry["id"], depth + 1, seen)
                else:
                    yield self._file(entry)
            token = page.get("nextPageToken")
            if not token:
                return

    def _file(self, entry: dict) -> Item:
        file_id, name, mime = entry["id"], entry["name"], entry["mimeType"]
        link = entry.get("webViewLink")
        try:
            if mime in EXPORTS:
                export_type, extension, _ = EXPORTS[mime]
                data = self._api_bytes(f"{API}/files/{file_id}/export", {"mimeType": export_type})
                return SourceItem(file_id, name, extension, data, link)
            extension = PurePosixPath(name).suffix.lower()
            if extension not in app_config.ALLOWED_TYPES:
                return SkippedItem(file_id, name, "Unsupported file type")
            if int(entry.get("size") or 0) > app_config.MAX_UPLOAD_BYTES:
                return SkippedItem(file_id, name, "File is larger than the upload limit")
            data = self._api_bytes(f"{API}/files/{file_id}", {"alt": "media", "supportsAllDrives": "true"})
            return SourceItem(file_id, PurePosixPath(name).stem, extension, data, link)
        except SourceError as exc:  # one unreadable file doesn't stop the rest of the folder
            return SkippedItem(file_id, name, str(exc))

    def _public_file(self, file_id: str, google_type: str) -> SourceItem:
        _, extension, template = EXPORTS[google_type]
        fetched = fetch(
            self.client,
            template.format(id=file_id),
            allow_private=False,
            max_bytes=app_config.MAX_UPLOAD_BYTES,
        )
        if fetched.content_type in HTML_TYPES:
            # Google answers a private file with its sign-in page rather than an error.
            raise SourceError("That file isn't shared publicly. Share it as 'anyone with the link', or set up a service account.")
        title = PurePosixPath(fetched.filename).stem if fetched.filename else f"Google file {file_id[:8]}"
        link = template.split("/export")[0].format(id=file_id) + "/edit"
        return SourceItem(file_id, title, extension, fetched.data, link)

    # -- Drive API ------------------------------------------------------------
    def _headers(self) -> dict:
        if self._token_provider is None:
            self._token_provider = _service_account_tokens(self._key_file)
        return {"Authorization": f"Bearer {self._token_provider()}"}

    def _request(self, url: str, params: dict) -> httpx.Response:
        try:
            response = self.client.get(url, params=params, headers=self._headers())
        except httpx.HTTPError as exc:
            raise FetchError("Google Drive is unavailable") from exc
        if response.status_code == 404:
            raise SourceError("File or folder not found. Is it shared with the service account?")
        if response.status_code in (401, 403):
            raise SourceError("Google Drive refused access. Share the file or folder with the service account.")
        if response.status_code >= 400:
            raise FetchError(f"Google Drive returned HTTP {response.status_code}")
        return response

    def _api_get(self, url: str, params: dict) -> dict:
        return self._request(url, params).json()

    def _api_bytes(self, url: str, params: dict) -> bytes:
        response = self._request(url, params)
        if len(response.content) > app_config.MAX_UPLOAD_BYTES:
            raise FetchError("File is larger than the upload limit")
        return response.content


def _service_account_tokens(path: str):
    """A function returning a valid access token, refreshed when it expires."""
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    try:
        credentials = service_account.Credentials.from_service_account_file(
            path, scopes=["https://www.googleapis.com/auth/drive.readonly"]
        )
    except (OSError, ValueError) as exc:
        raise SourceError("The Google service account file can't be read") from exc

    def token() -> str:
        if not credentials.valid:
            credentials.refresh(Request())
        return credentials.token

    return token
