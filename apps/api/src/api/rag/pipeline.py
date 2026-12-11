"""
The RAG flow, free of database and HTTP concerns so it can be tested with fakes:

    question (+ history) -> standalone query -> retrieve -> [no sources? refuse]
                         -> [follow-up: search again for facts the sources point to]
                         -> prompt -> stream answer -> validate citations -> Final
"""

import logging
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from api.llm.base import LLMError, LLMProvider, Usage
from api.rag.citations import Citation, build_citations
from api.rag.prompts import (
    NO_SOURCES_MESSAGE,
    build_condense_messages,
    build_follow_up_messages,
    build_messages,
)
from api.retrieval.types import RetrievedChunk

logger = logging.getLogger(__name__)

CONDENSE_MAX_TOKENS = 1000  # generous: reasoning models spend part of this budget thinking
FOLLOW_UP_MAX_TOKENS = 1000
FOLLOW_UP_MAX_QUERIES = 2
FOLLOW_UP_PER_QUERY = 2  # new chunks kept from each follow-up search
_LIST_PREFIX = re.compile(r"^\s*(?:[-*\u2022]|\d+[.)])\s*")
# A standalone value: 4100, $2,500, 3.5%, 14:00. Identifiers such as EX-22 are not matched.
_VALUE = re.compile(r"(?<![\w-])[$\u00a3\u20ac]?\d[\d,.:]*%?(?![\w-])")


@dataclass
class Token:
    text: str


@dataclass
class Final:
    answer: str  # cleaned of invalid citation markers; the UI should show this once streaming ends
    citations: list[Citation]
    refused: bool  # True = no reliable, source-backed answer was given
    standalone_query: str
    sources: list[RetrievedChunk] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)  # the answering model's call
    follow_up_queries: list[str] = field(default_factory=list)
    follow_up_usage: Usage = field(default_factory=Usage)  # the follow-up check, often a different model


def _standalone_query(question: str, history: list[tuple[str, str]], llm: LLMProvider) -> str:
    """Make a follow-up like "what about 2025?" searchable on its own. Falls back to the raw question."""
    if not history:
        return question
    try:
        rewritten = llm.complete(
            build_condense_messages(question, history), max_tokens=CONDENSE_MAX_TOKENS
        ).text.strip()
        return rewritten or question
    except LLMError as exc:
        logger.warning("Question rewrite failed, using the original question: %s", exc)
        return question


def strip_copied_values(query: str, question: str) -> str:
    """
    Remove numbers the follow-up model copied from the sources into a query. It is asked for the
    name of what to look up ("Finance Director extension"), but sometimes adds a value it saw next
    to a different entry ("Finance Director extension 4100", the Finance Helpdesk's number), which
    can pull the search toward that entry. Values the user's question contains are kept.
    """
    asked = {m.group().rstrip(".,:") for m in _VALUE.finditer(question)}
    kept = _VALUE.sub(lambda m: m.group() if m.group().rstrip(".,:") in asked else "", query)
    return " ".join(kept.split())


def parse_follow_up(text: str, question: str = "") -> list[str]:
    """The follow-up model's reply as search queries. "NONE" (or nothing usable) means no queries."""
    queries: list[str] = []
    for line in text.splitlines():
        query = _LIST_PREFIX.sub("", line).strip().strip('"\'').strip()
        query = strip_copied_values(query, question)
        if not query or query.upper().rstrip(".") == "NONE" or len(query) > 200:
            continue
        if query not in queries:
            queries.append(query)
    return queries[:FOLLOW_UP_MAX_QUERIES]


def _follow_up(
    question: str,
    sources: list[RetrievedChunk],
    retrieve: Callable[[str], list[RetrievedChunk]],
    llm: LLMProvider,
) -> tuple[list[str], list[RetrievedChunk], Usage]:  # llm here is the follow-up model
    """
    Second retrieval hop, for questions whose answer is split across documents and the link is
    only visible in the first results: "who approves a $2,500 claim, and what is their extension?"
    finds "Finance Director" in the expense policy, then needs the directory row for that title.
    Any failure leaves the first results unchanged.
    """
    try:
        reply = llm.complete(build_follow_up_messages(question, sources), max_tokens=FOLLOW_UP_MAX_TOKENS)
    except LLMError as exc:
        logger.warning("Follow-up check failed, answering from the first results: %s", exc)
        return [], [], Usage()

    queries = parse_follow_up(reply.text, question)
    seen = {s.chunk_id for s in sources}
    extra: list[RetrievedChunk] = []
    for query in queries:
        added = 0
        for chunk in retrieve(query):
            if chunk.chunk_id in seen:
                continue
            seen.add(chunk.chunk_id)
            extra.append(chunk)
            added += 1
            if added == FOLLOW_UP_PER_QUERY:
                break
    return queries, extra, reply.usage


def run_rag(
    question: str,
    history: list[tuple[str, str]],
    *,
    retrieve: Callable[[str], list[RetrievedChunk]],
    llm: LLMProvider,
    max_output_tokens: int,
    follow_up: bool = False,
    follow_up_llm: LLMProvider | None = None,
) -> Iterator[Token | Final]:
    """`follow_up_llm` runs the follow-up check (default: `llm`)."""
    standalone = _standalone_query(question, history, llm)
    sources = retrieve(standalone)

    # Nothing relevant retrieved: refuse WITHOUT calling the model (cheaper, and can't hallucinate).
    if not sources:
        yield Token(NO_SOURCES_MESSAGE)
        yield Final(
            answer=NO_SOURCES_MESSAGE,
            citations=[],
            refused=True,
            standalone_query=standalone,
        )
        return

    follow_up_queries: list[str] = []
    follow_up_usage = Usage()
    if follow_up:
        follow_up_queries, extra, follow_up_usage = _follow_up(standalone, sources, retrieve, follow_up_llm or llm)
        sources = sources + extra

    messages = build_messages(question, history, sources)
    parts: list[str] = []
    usage = Usage()
    for chunk in llm.stream(messages, max_tokens=max_output_tokens):
        if chunk.text:
            parts.append(chunk.text)
            yield Token(chunk.text)
        if chunk.usage:
            usage = chunk.usage

    citations, answer = build_citations("".join(parts).strip(), sources)
    yield Final(
        answer=answer,
        citations=citations,
        # An answer that cites nothing isn't grounded in the documents: flag it.
        refused=not citations,
        standalone_query=standalone,
        sources=sources,
        usage=usage,
        follow_up_queries=follow_up_queries,
        follow_up_usage=follow_up_usage,
    )