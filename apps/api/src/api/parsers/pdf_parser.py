import re

import pymupdf

from api.parsers.base import (
    ParsedDocument,
    ParsedSection,
    Parser,
    ParsingError,
    heading_path,
    normalize_text,
    push_heading,
)

MAX_PAGES = 1000
MIN_AVG_CHARS_PER_PAGE = 10  # below this we assume the PDF is scanned images


def _clean_block(text: str) -> str:
    text = re.sub(r"-\n(?=[a-z])", "", text)  # re-join words hyphenated across lines
    return re.sub(r"\s*\n\s*", " ", text).strip()  # PDF line breaks are layout, not meaning


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _text_blocks(page: "pymupdf.Page") -> list[str]:
    """Raw text of each text block on the page, in reading order (images are skipped)."""
    blocks = []
    for block in page.get_text("blocks", sort=True):
        if block[6] == 0 and block[4].strip():  # 0 = text block, 1 = image
            blocks.append(block[4])
    return blocks


class PdfParser(Parser):
    """
    One or more sections per page, with the page number kept for citations.

    Heading paths come from the PDF's outline (bookmarks). When a bookmarked heading can be
    found on its page as a line of its own, the page is split there, so each section gets the
    right heading even on short PDFs where several headings share a page. If a heading can't
    be located, it applies from the start of its page instead.

    Not supported (reported as clear errors where detectable): scanned PDFs (needs OCR) and
    password-protected files. Tables are extracted as plain text, not structure.
    """

    extensions = (".pdf",)

    def parse(self, data: bytes) -> ParsedDocument:
        try:
            doc = pymupdf.open(stream=data, filetype="pdf")
        except Exception as exc:  # noqa: BLE001
            raise ParsingError("PDF could not be opened (file may be corrupt)") from exc

        with doc:
            if doc.needs_pass:
                raise ParsingError("PDF is password-protected")
            page_count = doc.page_count
            if page_count == 0:
                raise ParsingError("PDF has no pages")
            if page_count > MAX_PAGES:
                raise ParsingError(f"PDF has more than {MAX_PAGES} pages")

            try:
                outline = [
                    (level, title.strip(), page)
                    for level, title, page in doc.get_toc(simple=True)
                    if title.strip() and page >= 1
                ]
            except Exception:  # noqa: BLE001  (a broken outline shouldn't fail the whole file)
                outline = []
            outline.sort(key=lambda entry: entry[2])  # stable: keeps order within a page

            sections: list[ParsedSection] = []
            stack: list[tuple[int, str]] = []
            next_entry = 0

            for page_number, page in enumerate(doc, start=1):
                raw_blocks = _text_blocks(page)

                # Headings that point to earlier pages and haven't been applied yet.
                while next_entry < len(outline) and outline[next_entry][2] < page_number:
                    level, title, _ = outline[next_entry]
                    push_heading(stack, level, title)
                    next_entry += 1

                # Headings on this page: find each one as the first line of a text block.
                on_page = []
                while next_entry < len(outline) and outline[next_entry][2] == page_number:
                    on_page.append(outline[next_entry])
                    next_entry += 1

                located: dict[int, tuple[int, str]] = {}
                cursor = 0
                for level, title, _ in on_page:
                    wanted = _norm(title)
                    found = next(
                        (
                            i
                            for i in range(cursor, len(raw_blocks))
                            if _norm(raw_blocks[i].split("\n", 1)[0]) == wanted
                        ),
                        None,
                    )
                    if found is None:
                        push_heading(stack, level, title)  # fallback: applies from the page start
                    else:
                        located[found] = (level, title)
                        cursor = found + 1

                paragraphs: list[str] = []

                def flush() -> None:
                    text = normalize_text("\n\n".join(paragraphs), compat=True)
                    paragraphs.clear()
                    if text:
                        sections.append(
                            ParsedSection(
                                text=text, page_number=page_number, heading_path=heading_path(stack)
                            )
                        )

                for index, raw in enumerate(raw_blocks):
                    if index in located:
                        flush()
                        level, title = located[index]
                        push_heading(stack, level, title)
                        # The heading line itself lives in heading_path; keep any text after it.
                        raw = raw.split("\n", 1)[1] if "\n" in raw else ""
                    cleaned = _clean_block(raw)
                    if cleaned:
                        paragraphs.append(cleaned)
                flush()

            total_chars = sum(len(s.text) for s in sections)
            if total_chars == 0 or total_chars / page_count < MIN_AVG_CHARS_PER_PAGE:
                raise ParsingError(
                    "No extractable text found. This looks like a scanned PDF, "
                    "which isn't supported yet (OCR is not available)."
                )

            meta = doc.metadata or {}
            metadata = {
                k: v for k, v in {"title": meta.get("title"), "author": meta.get("author")}.items() if v
            }
            return ParsedDocument(sections=sections, page_count=page_count, metadata=metadata)