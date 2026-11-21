import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Expectation:
    """A retrieved chunk satisfies this if it is from `document` and contains ANY of `contains`."""

    document: str
    contains: list[str]


@dataclass
class Question:
    id: str
    category: str
    question: str
    answerable: bool
    reference_answer: str
    expected: list[Expectation] = field(default_factory=list)


@dataclass
class Dataset:
    name: str
    version: int
    questions: list[Question]


def load_dataset(path: str | Path) -> Dataset:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    questions: list[Question] = []
    seen: set[str] = set()

    for item in raw["questions"]:
        question = Question(
            id=item["id"],
            category=item["category"],
            question=item["question"],
            answerable=bool(item["answerable"]),
            reference_answer=item.get("reference_answer", ""),
            expected=[Expectation(e["document"], list(e["contains"])) for e in item.get("expected", [])],
        )
        if question.id in seen:
            raise ValueError(f"Duplicate question id: {question.id}")
        seen.add(question.id)
        if question.answerable:
            if not question.expected or any(not e.contains for e in question.expected):
                raise ValueError(f"{question.id}: an answerable question needs expectations with phrases")
        elif question.expected:
            raise ValueError(f"{question.id}: an unanswerable question must have no expectations")
        questions.append(question)

    if not questions:
        raise ValueError("The dataset has no questions")
    return Dataset(name=raw.get("name", "dataset"), version=int(raw.get("version", 1)), questions=questions)