"""uv run python -m sopeval [--api-url URL] [--judge gemini|claude] [--only Q01,Q05]

Asks every test-set question of the running API (against its live index and chosen
answer model), judges the answers and writes a report to reports/."""

import argparse
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import httpx

from sopeval.client import Answer, Api, ApiError
from sopeval.config import Config
from sopeval.judge import ClaudeJudge, GeminiJudge, JudgeError, Judges, Judgment
from sopeval.report import RunInfo, write
from sopeval.score import Result, measures
from sopeval.testset import Question, export_csv, parse_csv, service_account_token

ROOT = Path(__file__).resolve().parents[1]  # tools/eval
DEFAULT_ENV = ROOT.parents[1] / "services" / "api" / ".env"


def make_judges(config: Config, http: httpx.Client, first: str, sleep=time.sleep) -> Judges:
    """The chosen judge, then the other when its key is set."""
    keys = {"gemini": config.gemini_api_key, "claude": config.anthropic_api_key}
    if not keys[first]:
        raise JudgeError(f"No key for the {first} judge in the API's .env.")

    def make(name: str):
        if name == "gemini":
            return GeminiJudge(http, config.gemini_api_key, config.gemini_model, sleep)
        return ClaudeJudge(http, config.anthropic_api_key, config.anthropic_model, sleep)

    order = [first, *(n for n in keys if n != first and keys[n])]
    return Judges([make(n) for n in order])


def score_one(q: Question, api: Api, judge: Callable[..., Judgment]) -> Result:
    start = time.monotonic()
    try:
        search = api.search(q.question)
    except ApiError as e:
        result = Result(q, None, Answer(error=f"Search failed: {e}"))
        result.search_seconds = round(time.monotonic() - start, 1)
        return result
    search_seconds = round(time.monotonic() - start, 1)
    result = Result(q, search, api.ask(q.question), search_seconds=search_seconds)
    if not q.answerable or result.answer.error:
        return result
    if result.refused:
        result.judgment = Judgment("wrong", "Refused a question the SOPs answer.", "rule")
        return result
    start = time.monotonic()
    try:
        result.judgment = judge(q.question, q.expected, result.answer.text)
    except JudgeError as e:
        result.judge_error = str(e)
    result.judge_seconds = round(time.monotonic() - start, 1)
    return result


def run(
    config: Config,
    http: httpx.Client,
    token: Callable[[], str],
    judge: Judges,
    out: Path,
    only: set[str] | None = None,
    log: Callable[[str], None] = lambda line: print(line, flush=True),
) -> Path:
    started = datetime.now(UTC)
    clock = time.monotonic()
    api = Api(http, config.api_url, config.internal_secret)
    status = api.status()
    index = status.get("active")
    if not index:
        raise ApiError("The API has no SOP index. Resync on the Admin page first.")
    if not config.test_set_id:
        raise ApiError("SOP_TEST_SET_ID is not set in the API's .env.")
    csv_text = export_csv(http, config.test_set_id, token)
    questions = parse_csv(csv_text)
    if only:
        questions = [q for q in questions if q.id in only]
    log(f"{len(questions)} questions against {index['encoder']} ({index['sections']} sections)")

    results = []
    for q in questions:
        r = score_one(q, api, judge)
        results.append(r)
        verdict = r.judgment.verdict if r.judgment else (r.judge_error and "judge failed") or ""
        log(
            f"{q.id} found={'y' if r.found_any else 'n'} cited={'y' if r.cited_any else 'n'} "
            f"refused={'y' if r.refused else 'n'} {verdict} "
            f"(search {r.search_seconds}s, answer {r.answer.seconds}s, judge {r.judge_seconds}s)"
            + (f" ERROR {r.answer.error}" if r.answer.error else "")
        )

    chosen = (status.get("answer_models") or {}).get("chosen")
    info = RunInfo(
        started=started.strftime("%Y-%m-%d %H:%M UTC"),
        api_url=config.api_url,
        encoder=index["encoder"],
        index_built=index.get("built_at"),
        sections=index.get("sections"),
        answer_model=chosen,
        judge=" then ".join(j.name for j in judge.judges),
        seconds=time.monotonic() - clock,
    )
    stem = f"{started:%Y%m%d-%H%M%S}-{index['encoder']}"
    path = write(out, stem, info, results, csv_text)
    for m in measures(results):
        log(f"{'ok ' if m.met else 'NO '} {m.name}: {m.value} (target {m.target})")
    log(f"Report: {path}")
    return path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="sopeval", description=__doc__.splitlines()[0])
    p.add_argument("--api-url", default="http://localhost:8080")
    p.add_argument("--env", type=Path, default=DEFAULT_ENV, help="the API's .env")
    p.add_argument("--judge", choices=("gemini", "claude"), default="gemini")
    p.add_argument("--only", help="question ids, comma-separated (Q01,Q05)")
    p.add_argument("--out", type=Path, default=ROOT / "reports")
    args = p.parse_args(argv)

    config = Config.load(args.env, args.api_url)
    only = {s.strip() for s in args.only.split(",")} if args.only else None
    with httpx.Client(timeout=httpx.Timeout(60.0, connect=10.0), follow_redirects=True) as http:
        try:
            judges = make_judges(config, http, args.judge)
            run(
                config,
                http,
                service_account_token(config.service_account_file),
                judges,
                args.out,
                only,
            )
        except (ApiError, JudgeError, RuntimeError, ValueError) as e:
            print(f"Stopped: {e}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
