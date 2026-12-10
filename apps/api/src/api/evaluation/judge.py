"""LLM-as-judge for end-to-end answers, plus the aggregation of its verdicts."""

import json
import re
from dataclasses import dataclass
from statistics import mean

from api.llm.base import LLMMessage

JUDGE_SYSTEM = """You are a strict but fair grader for an AI assistant that answers questions from company documents.

You will be given a question, a reference answer listing the key facts, the assistant's answer, and the source passages the assistant was shown. Each passage starts with a line naming its file, page and section.

Judge two things SEPARATELY:
- correct: the answer contains the key facts of the reference answer and does not contradict them. Extra detail is fine as long as the sources support it; do NOT mark an answer incorrect just because it says more than the reference. Mark it incorrect only if a key fact is missing or wrong. A refusal to answer is not correct.
- faithful: are the claims the answer makes supported by the source passages (including the file, page and section named in each passage's first line)? Judge only what the answer asserts. Leaving something out does NOT make an answer unfaithful. If the answer only declines to answer, faithful is true.

Reply with ONLY a JSON object, no other text:
{"correct": true or false, "faithful": true or false, "reason": "one short sentence"}"""


class JudgeParseError(ValueError):
    pass


@dataclass
class Judgement:
    correct: bool
    faithful: bool
    reason: str


def build_judge_messages(
    question: str, reference: str, answer: str, sources: list[tuple[int, str]]
) -> list[LLMMessage]:
    passages = "\n\n".join(f"[{number}] {text}" for number, text in sources) or "(none)"
    return [
        LLMMessage("system", JUDGE_SYSTEM),
        LLMMessage(
            "user",
            f"Question: {question}\n\nReference answer: {reference}\n\n"
            f"Assistant's answer: {answer}\n\nSource passages:\n{passages}",
        ),
    ]


def parse_judgement(text: str) -> Judgement:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise JudgeParseError(f"No JSON object in judge reply: {text[:120]!r}")
    try:
        data = json.loads(match.group(0))
        return Judgement(
            correct=bool(data["correct"]),
            faithful=bool(data["faithful"]),
            reason=str(data.get("reason", ""))[:300],
        )
    except (json.JSONDecodeError, KeyError) as exc:
        raise JudgeParseError(f"Could not read judge reply: {text[:120]!r}") from exc


def aggregate_answers(records: list[dict]) -> dict:
    """`records` are per-question dicts produced by the answers command."""
    answerable = [r for r in records if r["answerable"]]
    unanswerable = [r for r in records if not r["answerable"]]
    judged = [r for r in answerable if r.get("judgement")]

    def rate(items: list[dict], key) -> float | None:
        return round(mean(1.0 if key(r) else 0.0 for r in items), 4) if items else None

    return {
        "answerable": {
            "n": len(answerable),
            "judged": len(judged),
            "correct": rate(judged, lambda r: r["judgement"]["correct"]),
            "faithful": rate(judged, lambda r: r["judgement"]["faithful"]),
            "cited_a_source": rate(answerable, lambda r: bool(r["citations"])),
            "wrongly_refused": rate(answerable, lambda r: r["refused"]),
        },
        "unanswerable": {
            "n": len(unanswerable),
            "correctly_refused": rate(unanswerable, lambda r: r["refused"]),
        },
        "latency_ms": {
            "mean": round(mean(r["latency_ms"] for r in records), 1) if records else 0.0,
        },
        "tokens": {
            "prompt": sum(r.get("prompt_tokens") or 0 for r in records),
            "completion": sum(r.get("completion_tokens") or 0 for r in records),
            "follow_up_prompt": sum(r.get("follow_up_prompt_tokens") or 0 for r in records),
            "follow_up_completion": sum(r.get("follow_up_completion_tokens") or 0 for r in records),
        },
    }