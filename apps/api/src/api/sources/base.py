"""
Connected sources: places documents come from other than a file upload.

A connector turns a source's settings (a URL, a Drive folder, a Notion page...) into a stream
of items. Each item is a file in a format the existing parsers already read (Markdown for
web, Notion and Confluence pages; DOCX/PDF/CSV for Google files), so everything after this
point (versioning, de-duplication, parsing, chunking, embedding) is the upload pipeline.
"""

import re
from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass


class SourceError(Exception):
    """A problem with the source as a whole. The message is safe to show to users."""


@dataclass
class SourceItem:
    external_id: str  # stable id at the source: a URL, a Drive file id, a Notion page id
    title: str  # becomes the document's name (and the label embedded with every chunk)
    extension: str  # ".md", ".pdf", ".docx", ".csv" or ".txt"
    data: bytes
    url: str | None = None  # where a person can open the original


@dataclass
class SkippedItem:
    external_id: str
    title: str
    reason: str


Item = SourceItem | SkippedItem


class Connector(ABC):
    kind: str
    label: str
    description: str

    def available(self) -> bool:
        """Whether the server has what this connector needs (credentials, ...)."""
        return True

    def unavailable_reason(self) -> str | None:
        return None

    def notes(self) -> str | None:
        """Limits worth telling the person adding a source (shown in the client)."""
        return None

    def close(self) -> None:
        client = getattr(self, "client", None)
        if client is not None:
            client.close()

    @abstractmethod
    def normalize_config(self, raw: dict) -> dict:
        """Validate what the user entered and return the settings to store. Raises SourceError."""

    @abstractmethod
    def default_name(self, config: dict) -> str: ...

    @abstractmethod
    def items(self, config: dict) -> Iterator[Item]:
        """Yield every item the source holds now. Raises SourceError if the source can't be read."""


def document_name(title: str, extension: str) -> str:
    """A readable filename for an item: "Billing Operations: GPO" -> "Billing Operations - GPO.md"."""
    name = re.sub(r"\s*[:|/\\]+\s*", " - ", title.strip())
    name = re.sub(r"\s+", " ", name).strip(" -.") or "Untitled"
    return name + extension


def markdown_document(title: str, body: str) -> bytes:
    """Markdown with the title as the top heading, so every chunk's heading path starts with it."""
    body = body.strip()
    first_line = body.split("\n", 1)[0]
    already_titled = first_line.startswith("#") and first_line.lstrip("#").strip().lower() == title.strip().lower()
    if not already_titled:
        body = f"# {title}\n\n{body}"
    return (body + "\n").encode("utf-8")
