"""flageval (docs/sop-links.md, 5c) against a fake API behind httpx.MockTransport."""

import json

import httpx
import pytest

from flageval.__main__ import main, run
from flageval.check import FlagApi
from sopeval.client import ApiError
from tests.fake import CONFIG

GOOD = {
    "text": "Same bill twice [FIN-02 §2]. Hold it [FIN-10 §6].",
    "steps": [{"text": "Compare the bills.", "cite": "FIN-03 §2"}],
    "sources": [
        {"tag": "FIN-02 §2"},
        {"tag": "FIN-10 §6"},
        {"tag": "FIN-03 §2"},
    ],
    "model": "claude-haiku-5-5",
}
EMAIL = {
    "to": "Midwest Paper",
    "to_kind": "vendor",
    "subject": "Two bills for $4,250.00",
    "body": "Hello,\n\nCould you confirm?",
    "sources": [{"tag": "FIN-03 §2"}],
}


def ndjson(*events: dict) -> httpx.Response:
    return httpx.Response(200, text="".join(json.dumps(e) + "\n" for e in events))


class FakeApi:
    def __init__(self):
        self.flags = {
            "open": [
                {
                    "id": "f1",
                    "rule_id": "duplicate_payment",
                    "title": "Duplicate",
                    "severity": "high",
                },
                {
                    "id": "f2",
                    "rule_id": "duplicate_payment",
                    "title": "Duplicate",
                    "severity": "high",
                },
                {"id": "f3", "rule_id": "missing_approval", "title": "Missing", "severity": "high"},
            ],
            "confirmed": [
                {"id": "f4", "rule_id": "round_amount", "title": "Round", "severity": "low"},
                {"id": "f5", "rule_id": "missing_approval", "title": "Missing", "severity": "high"},
            ],
            "dismissed": [],
        }
        self.citations = {
            "f1": ["FIN-02 §2"],
            "f3": ["FIN-01 §2", "FIN-01 §5"],
            "f4": ["FIN-02 §3"],
        }
        self.explanations = {
            "f1": [
                {"type": "writing", "model": "claude-haiku-5-5"},
                {"type": "done", "explanation": GOOD},
            ],
            # Cites only a procedure section, not the one the flag breaks.
            "f3": [{"type": "done", "explanation": {**GOOD, "text": "Hold it [FIN-10 §6]."}}],
            "f4": [
                {"type": "writing", "model": "gemini"},
                {"type": "failed", "model": "gemini", "message": "Busy."},
                {"type": "error", "message": "The assistant couldn't explain this flag."},
            ],
        }
        self.emails = {
            "f1": [{"type": "done", "follow_up": EMAIL}],
            "f3": [{"type": "done", "follow_up": {**EMAIL, "body": "Per FIN-01 we need it."}}],
            "f4": [{"type": "done", "follow_up": EMAIL}],
        }
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.headers["x-internal-secret"] == "secret"
        assert request.headers["x-user-access"] == "admin"
        path = request.url.path
        if path == "/flags":
            status = request.url.params["status"]
            return httpx.Response(200, json={"items": self.flags[status]})
        fid = path.split("/")[2]
        if path.endswith("/explanation"):
            return ndjson(*self.explanations[fid])
        if path.endswith("/follow-up"):
            return ndjson(*self.emails[fid])
        tags = self.citations[fid]
        return httpx.Response(200, json={"id": fid, "citations": [{"tag": t} for t in tags]})


@pytest.fixture
def fake():
    return FakeApi()


def client(fake) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(fake))


def test_one_flag_of_each_type_open_ones_first(fake):
    chosen = FlagApi(client(fake), "http://api.test", "secret").one_of_each()
    assert {k: v["id"] for k, v in chosen.items()} == {
        "duplicate_payment": "f1",
        "missing_approval": "f3",
        "round_amount": "f4",
    }


def test_each_type_checked_and_reported(fake, tmp_path):
    lines = []
    md, results = run(CONFIG, client(fake), tmp_path, again=True, email=True, log=lines.append)
    by = {r.rule_id: r for r in results}

    dup = by["duplicate_payment"]
    assert dup.cited == ["FIN-02 §2", "FIN-10 §6"]
    assert dup.cites_own and dup.steps_cited and dup.email_ok and dup.passed
    assert dup.explanation.models == ["claude-haiku-5-5"]

    missing = by["missing_approval"]
    assert missing.own == ["FIN-01 §2", "FIN-01 §5"]
    assert not missing.cites_own and not missing.passed
    assert missing.email_ok is False  # a vendor email naming FIN-01

    rnd = by["round_amount"]
    assert rnd.explanation.error == "The assistant couldn't explain this flag."
    assert rnd.explanation.failures == ["gemini: Busy."]
    assert not rnd.passed

    # Asked again: every write said so.
    writes = [r for r in fake.requests if r.method == "POST"]
    assert len(writes) == 6 and all(r.url.params["again"] == "true" for r in writes)

    report = md.read_text(encoding="utf-8")
    assert "**1 of 3 types pass**" in report
    assert "| duplicate_payment | high | FIN-02 §2 | FIN-02 §2, FIN-10 §6 | yes |" in report
    assert "> Could you confirm?" in report and "Failed first: gemini: Busy." in report
    saved = json.loads(md.with_suffix(".json").read_text(encoding="utf-8"))
    assert [r["passed"] for r in saved] == [True, False, False]
    assert lines[-1].startswith("1 of 3 pass.")


def test_cached_ones_and_no_email_by_default(fake, tmp_path):
    _, results = run(CONFIG, client(fake), tmp_path, again=False, email=False, log=lambda _: None)
    assert all(r.email is None and r.email_ok is None for r in results)
    writes = [r for r in fake.requests if r.method == "POST"]
    assert {r.url.path.rsplit("/", 1)[1] for r in writes} == {"explanation"}
    assert all(r.url.params["again"] == "false" for r in writes)


def test_only_some_types(fake, tmp_path):
    _, results = run(
        CONFIG, client(fake), tmp_path, False, False, {"duplicate_payment"}, log=lambda _: None
    )
    assert [r.rule_id for r in results] == ["duplicate_payment"]


def test_no_flags_stops_plainly(fake, tmp_path):
    fake.flags = {"open": [], "confirmed": [], "dismissed": []}
    with pytest.raises(ApiError, match="Run a full scan first"):
        run(CONFIG, client(fake), tmp_path, False, False, log=lambda _: None)


def test_no_api_stops_plainly(tmp_path, capsys):
    env = tmp_path / ".env"
    env.write_text("INTERNAL_SECRET=secret\n", encoding="utf-8")
    code = main(["--env", str(env), "--api-url", "http://127.0.0.1:9", "--out", str(tmp_path)])
    assert code == 1 and "Could not reach the API" in capsys.readouterr().err
