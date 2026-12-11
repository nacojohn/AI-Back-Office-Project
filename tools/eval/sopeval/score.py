"""The four measures and their targets (docs/assistant.md, "Scoring (4f)")."""

from dataclasses import dataclass

from sopeval.client import Answer, Search
from sopeval.judge import Judgment
from sopeval.testset import Question, Section, section_of


@dataclass
class Result:
    q: Question
    search: Search | None
    answer: Answer
    judgment: Judgment | None = None
    judge_error: str | None = None
    search_seconds: float = 0.0
    judge_seconds: float = 0.0

    @property
    def found(self) -> set[Section]:
        hits = self.search.hits if self.search else []
        return {s for h in hits if (s := section_of(h["tag"]))}

    @property
    def cited(self) -> set[Section]:
        return {s for t in self.answer.cited if (s := section_of(t))}

    @property
    def found_any(self) -> bool:
        return bool(self.q.sections & self.found)

    @property
    def found_all(self) -> bool:
        return self.q.sections <= self.found

    @property
    def cited_any(self) -> bool:
        return bool(self.q.sections & self.cited)

    @property
    def refused(self) -> bool:
        return self.answer.refused and not self.answer.error


@dataclass
class Measure:
    name: str
    value: str
    target: str
    met: bool


def pct(n: int, d: int) -> str:
    return f"{n} of {d} ({100 * n / d:.0f}%)" if d else "none"


def measures(results: list[Result]) -> list[Measure]:
    answerable = [r for r in results if r.q.answerable and r.q.sections]
    unanswerable = [r for r in results if not r.q.answerable]
    judged = [r for r in results if r.q.answerable]
    found = sum(r.found_any for r in answerable)
    cited = sum(r.cited_any for r in answerable)
    refused_right = sum(r.refused for r in unanswerable)
    refused_wrong = sum(r.refused for r in judged)
    correct = sum(r.judgment is not None and r.judgment.verdict == "correct" for r in judged)
    return [
        Measure(
            "Right section found (any expected section in the 6)",
            pct(found, len(answerable)),
            "90% or more",
            bool(answerable) and found / len(answerable) >= 0.9,
        ),
        Measure(
            "Right section cited (any expected section cited)",
            pct(cited, len(answerable)),
            "85% or more",
            bool(answerable) and cited / len(answerable) >= 0.85,
        ),
        Measure(
            "Unanswerable questions refused",
            f"{refused_right} of {len(unanswerable)}",
            f"{max(len(unanswerable) - 1, 0)} or more",
            refused_right >= len(unanswerable) - 1,
        ),
        Measure(
            "Answerable questions wrongly refused",
            f"{refused_wrong} of {len(judged)}",
            "2 or fewer",
            refused_wrong <= 2,
        ),
        Measure(
            "Correct answers (judged)",
            pct(correct, len(judged)),
            "85% or more",
            bool(judged) and correct / len(judged) >= 0.85,
        ),
    ]


@dataclass
class Spread:
    """Distance from each question to its closest section, answerable against not: the
    refusal threshold should sit between them, above every answerable one."""

    answerable: list[float]
    unanswerable: list[float]
    threshold: float | None

    @property
    def answerable_far(self) -> int:
        """Answerable questions the threshold would refuse without a model."""
        if self.threshold is None:
            return 0
        return sum(d > self.threshold for d in self.answerable)


def spread(results: list[Result]) -> Spread:
    def closest(rs):
        return sorted(r.search.closest for r in rs if r.search and r.search.closest is not None)

    threshold = next((r.search.refuse_distance for r in results if r.search), None)
    return Spread(
        closest([r for r in results if r.q.answerable]),
        closest([r for r in results if not r.q.answerable]),
        threshold,
    )


def is_miss(r: Result) -> bool:
    if r.answer.error or r.judge_error:
        return True
    if not r.q.answerable:
        return not r.refused
    return (
        (bool(r.q.sections) and not (r.found_any and r.cited_any))
        or r.refused
        or r.judgment is None
        or r.judgment.verdict != "correct"
    )
