"""uv run python -m flageval [--api-url URL] [--again] [--email] [--only duplicate_payment,...]

Explains one flag of each type through the running API (cached ones are read back unless
--again), checks each explanation cites its flag's SOP section, and with --email drafts
and checks the follow-up email too. Writes a report to reports/; exits 1 when any type
fails its check."""

import argparse
import json
import sys
import time
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import httpx

from flageval.check import FlagApi, Result, check_one
from sopeval.client import ApiError
from sopeval.config import Config

ROOT = Path(__file__).resolve().parents[1]  # tools/eval
DEFAULT_ENV = ROOT.parents[1] / "services" / "api" / ".env"


def yes(value: bool | None) -> str:
    return "n/a" if value is None else ("yes" if value else "**no**")


def markdown(results: list[Result], started: str, api_url: str, again: bool, seconds: float):
    passed = sum(r.passed for r in results)
    lines = [
        "# Flag explanations: every flag type",
        "",
        f"Run {started} against {api_url}, "
        f"{'written again' if again else 'cached ones read back'}, in {seconds:.0f} seconds.",
        "",
        f"**{passed} of {len(results)} types pass**: the explanation cites the section the "
        "flag breaks, every step cites a section that was sent"
        + (
            ", and the email follows a section (a vendor's has no SOP code)."
            if any(r.email for r in results)
            else "."
        ),
        "",
        "| Check | Severity | Breaks | Cited | Own cited | Steps | Steps cited | Email | "
        "Model | Seconds |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        e = r.explanation
        model = ", ".join(e.models) or ("cached" if e.done else "")
        email = yes(r.email_ok)
        if r.email and r.email.done:
            email += f" ({r.email.done.get('to_kind')}: {r.email.done.get('to')})"
        lines.append(
            f"| {r.rule_id} | {r.severity} | {', '.join(r.own)} | {', '.join(r.cited)} | "
            f"{yes(r.cites_own)} | {len(r.steps)} | {yes(r.steps_cited)} | {email} | "
            f"{model} | {e.seconds} |"
        )
    lines += ["", "## Each explanation", ""]
    for r in results:
        lines += [f"### {r.title} (`{r.rule_id}`)", ""]
        if r.explanation.error:
            lines += [f"Error: {r.explanation.error}", ""]
        for f in r.explanation.failures:
            lines += [f"- Failed first: {f}"]
        if r.explanation.done:
            lines += [r.text, ""]
            lines += [f"{i}. {s['text']} [{s['cite']}]" for i, s in enumerate(r.steps, 1)]
            lines += [""]
        if r.email:
            if r.email.error:
                lines += [f"Email error: {r.email.error}", ""]
            elif r.email.done:
                d = r.email.done
                lines += [f"**Email to {d['to']}** ({d['to_kind']}): {d['subject']}", ""]
                lines += ["> " + line if line else ">" for line in d["body"].splitlines()]
                lines += [""]
    return "\n".join(lines) + "\n"


def run(
    config: Config,
    http: httpx.Client,
    out: Path,
    again: bool,
    email: bool,
    only: set[str] | None = None,
    log: Callable[[str], None] = lambda line: print(line, flush=True),
) -> tuple[Path, list[Result]]:
    started = datetime.now(UTC)
    clock = time.monotonic()
    api = FlagApi(http, config.api_url, config.internal_secret)
    chosen = api.one_of_each()
    if only:
        chosen = {k: v for k, v in chosen.items() if k in only}
    if not chosen:
        raise ApiError("No flags to explain. Run a full scan first.")
    log(f"{len(chosen)} flag types")
    results = []
    for rule_id in sorted(chosen):
        r = check_one(api, chosen[rule_id], again, email)
        results.append(r)
        log(
            f"{'ok ' if r.passed else 'NO '} {rule_id}: cites {', '.join(r.cited) or 'nothing'} "
            f"(breaks {', '.join(r.own)}), {len(r.steps)} steps, {r.explanation.seconds}s"
            + (f", email {yes(r.email_ok)}" if r.email else "")
            + (f" ERROR {r.explanation.error}" if r.explanation.error else "")
        )
    seconds = time.monotonic() - clock
    out.mkdir(parents=True, exist_ok=True)
    stem = f"{started:%Y%m%d-%H%M%S}-flags"
    md = out / f"{stem}.md"
    md.write_text(
        markdown(results, started.strftime("%Y-%m-%d %H:%M UTC"), config.api_url, again, seconds),
        encoding="utf-8",
    )
    (out / f"{stem}.json").write_text(
        json.dumps([asdict(r) | {"passed": r.passed} for r in results], indent=1),
        encoding="utf-8",
    )
    log(f"{sum(r.passed for r in results)} of {len(results)} pass. Report: {md}")
    return md, results


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="flageval", description=__doc__.splitlines()[0])
    p.add_argument("--api-url", default="http://localhost:8080")
    p.add_argument("--env", type=Path, default=DEFAULT_ENV, help="the API's .env")
    p.add_argument("--again", action="store_true", help="write them again, not the cached ones")
    p.add_argument("--email", action="store_true", help="draft and check the follow-up emails")
    p.add_argument("--only", help="flag types, comma-separated (duplicate_payment,round_amount)")
    p.add_argument("--out", type=Path, default=ROOT / "reports")
    args = p.parse_args(argv)

    config = Config.load(args.env, args.api_url)
    only = {s.strip() for s in args.only.split(",")} if args.only else None
    with httpx.Client(timeout=httpx.Timeout(60.0, connect=10.0)) as http:
        try:
            _, results = run(config, http, args.out, args.again, args.email, only)
        except ApiError as e:
            print(f"Stopped: {e}", file=sys.stderr)
            return 1
    return 0 if all(r.passed for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
