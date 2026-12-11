"""The report: Markdown for people, JSON for comparing runs, and the copy of the test
set it used."""

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from sopeval.score import Result, is_miss, measures, spread


@dataclass
class RunInfo:
    started: str  # ISO time, UTC
    api_url: str
    encoder: str
    index_built: str | None
    sections: int | None
    answer_model: str | None  # the Admin's choice
    judge: str
    seconds: float


def fmt(values: list[float]) -> str:
    return f"{values[0]:.2f} to {values[-1]:.2f}" if values else "none"


def tags(hits: list[dict], n: int = 6) -> str:
    return ", ".join(f"{h['tag']} ({h['distance']:.2f})" for h in hits[:n]) or "none"


def markdown(info: RunInfo, results: list[Result]) -> str:
    ms = measures(results)
    sp = spread(results)
    models = Counter(r.answer.model or "none (refused before a model)" for r in results)
    lines = [
        f"# SOP assistant score, {info.started}",
        "",
        f"- API: {info.api_url}",
        f"- Index: {info.encoder}, {info.sections} sections, built {info.index_built}",
        f"- Answer model chosen: {info.answer_model}; answers written by "
        + ", ".join(f"{m} ({n})" for m, n in models.most_common()),
        f"- Judge: {info.judge}",
        f"- {len(results)} questions in {info.seconds / 60:.1f} minutes",
        "",
        "| Measure | Result | Target | Met |",
        "| --- | --- | --- | --- |",
        *(f"| {m.name} | {m.value} | {m.target} | {'yes' if m.met else 'NO'} |" for m in ms),
        "",
        "## Distance to the closest section",
        "",
        f"- Answerable: {fmt(sp.answerable)}",
        f"- Not answerable: {fmt(sp.unanswerable)}",
        f"- Refusal threshold for {info.encoder}: {sp.threshold}; answerable questions beyond "
        f"it (refused without a model): {sp.answerable_far}",
        "",
        "## Every question",
        "",
        "| ID | Answerable | Found | Cited | Refused | Verdict | Closest | Model | Seconds |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        verdict = r.judgment.verdict if r.judgment else ("error" if r.judge_error else "")
        closest = f"{r.search.closest:.2f}" if r.search and r.search.closest is not None else ""
        lines.append(
            f"| {r.q.id} | {'yes' if r.q.answerable else 'no'} "
            f"| {yes_no(r.found_any) if r.q.sections else ''} "
            f"| {yes_no(r.cited_any) if r.q.sections else ''} "
            f"| {yes_no(r.refused)} | {verdict} | {closest} | {r.answer.model or ''} "
            f"| {r.answer.seconds} |"
        )
    misses = [r for r in results if is_miss(r)]
    lines += ["", f"## Misses ({len(misses)})", ""]
    for r in misses:
        lines += [
            f"### {r.q.id}: {r.q.question}",
            "",
            f"- Expected ({r.q.source}): {r.q.expected}",
            f"- Found: {tags(r.search.hits) if r.search else 'search failed'}",
            f"- Cited: {', '.join(r.answer.cited) or 'none'}",
        ]
        if r.judgment:
            lines.append(
                f"- Verdict: {r.judgment.verdict} ({r.judgment.judge}): {r.judgment.reason}"
            )
        if r.judge_error:
            lines.append(f"- Judge failed: {r.judge_error}")
        if r.answer.error:
            lines.append(f"- Error: {r.answer.error}")
        lines += ["", "> " + (r.answer.text or "(no answer)").replace("\n", "\n> "), ""]
    return "\n".join(lines) + "\n"


def yes_no(value: bool) -> str:
    return "yes" if value else "no"


def as_json(info: RunInfo, results: list[Result]) -> dict:
    return {
        "run": info.__dict__,
        "measures": [m.__dict__ for m in measures(results)],
        "questions": [
            {
                "id": r.q.id,
                "answerable": r.q.answerable,
                "expected_sections": sorted(f"{c} §{n}" for c, n in r.q.sections),
                "found": [{"tag": h["tag"], "distance": h["distance"]} for h in r.search.hits]
                if r.search
                else None,
                "far": r.search.far if r.search else None,
                "found_any": r.found_any,
                "found_all": r.found_all,
                "cited": r.answer.cited,
                "cited_any": r.cited_any,
                "refused": r.refused,
                "removed": r.answer.removed,
                "model": r.answer.model,
                "seconds": r.answer.seconds,
                "error": r.answer.error,
                "verdict": r.judgment.verdict if r.judgment else None,
                "reason": r.judgment.reason if r.judgment else None,
                "judge": r.judgment.judge if r.judgment else None,
                "judge_error": r.judge_error,
                "answer": r.answer.text,
            }
            for r in results
        ],
    }


def write(out: Path, stem: str, info: RunInfo, results: list[Result], test_set_csv: str) -> Path:
    """Writes <stem>.md, <stem>.json and <stem>-test-set.csv; returns the Markdown path."""
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{stem}-test-set.csv").write_text(test_set_csv, encoding="utf-8", newline="")
    (out / f"{stem}.json").write_text(
        json.dumps(as_json(info, results), indent=2, ensure_ascii=False), encoding="utf-8"
    )
    path = out / f"{stem}.md"
    path.write_text(markdown(info, results), encoding="utf-8")
    return path
