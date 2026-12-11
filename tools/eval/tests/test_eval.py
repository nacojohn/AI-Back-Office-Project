import json

import httpx
import pytest

from sopeval.__main__ import make_judges, run
from sopeval.client import ApiError
from sopeval.config import Config, read_env
from sopeval.judge import ClaudeJudge, GeminiJudge, JudgeError, Judges
from sopeval.score import Result, measures
from sopeval.testset import parse_csv, parse_sources, section_of
from tests.fake import CONFIG, World, answered, hit, sheet

ROWS = [
    [
        "Q01",
        "Who approves $3,200?",
        "The Controller.",
        "FIN-01, Section 2",
        "Yes",
        "Single fact",
        "Easy",
    ],
    [
        "Q02",
        "Can Priya approve her bill?",
        "No.",
        "FIN-01, Section 4; ONB-02, Section 4",
        "Yes",
        "Multi-document",
        "Easy",
    ],
    ["Q03", "Dress code?", "Not covered. Ask Grace Kim.", "None", "No", "Out of scope", "Easy"],
    [
        "Q04",
        "Parental leave?",
        "Not covered. Ask Grace Kim.",
        "None",
        "No",
        "Out of scope",
        "Medium",
    ],
]


@pytest.fixture
def world():
    w = World(sheet(ROWS))
    w.searches["Who approves $3,200?"] = [hit("FIN-01 §2", 0.23), hit("FIN-01 §3", 0.26)]
    w.answers["Who approves $3,200?"] = answered("The Controller [FIN-01 §2].", ["FIN-01 §2"])
    w.searches["Can Priya approve her bill?"] = [hit("FIN-02 §2", 0.30), hit("ONB-02 §2", 0.31)]
    w.answers["Can Priya approve her bill?"] = [
        {"type": "text", "text": "The SOPs don't cover this."},
        {"type": "end", "refused": True, "cited": [], "removed": 0, "model": "claude-haiku-5-5"},
    ]
    w.answers["Parental leave?"] = answered("You get 12 weeks [HR-01 §2].", ["HR-01 §2"])
    w.searches["Parental leave?"] = [hit("HR-01 §2", 0.38)]
    return w


def client(world) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(world))


def no_sleep(seconds: float) -> None:
    pass


def score(world, tmp_path, **kwargs):
    http = client(world)
    judges = make_judges(CONFIG, http, "gemini", no_sleep)
    logged = []
    path = run(CONFIG, http, lambda: "drive-token", judges, tmp_path, log=logged.append, **kwargs)
    return path, logged


# The test set


def test_sources_are_read_as_sections():
    assert parse_sources("FIN-01, Section 2") == {("FIN-01", 2)}
    assert parse_sources("FIN-01, Section 4; ONB-02, Section 4") == {("FIN-01", 4), ("ONB-02", 4)}
    assert parse_sources("VEN-01, Sections 3 and 4") == {("VEN-01", 3), ("VEN-01", 4)}
    assert parse_sources("FIN-04, Sections 2, 3 and 5") == {("FIN-04", n) for n in (2, 3, 5)}
    assert parse_sources("None") == frozenset()
    assert section_of("FIN-01 §2") == ("FIN-01", 2)
    assert section_of("Remote Work") is None


def test_the_sheet_is_read_and_checked():
    qs = parse_csv(sheet(ROWS) + ",,,,,,\n")  # a blank row is skipped
    assert [q.id for q in qs] == ["Q01", "Q02", "Q03", "Q04"]
    assert qs[1].sections == {("FIN-01", 4), ("ONB-02", 4)} and qs[1].answerable
    assert not qs[2].answerable and qs[2].sections == frozenset()
    with pytest.raises(ValueError, match="no column Difficulty"):
        parse_csv(
            'ID,Question,Expected answer,"Source (SOP, section)",Answerable from SOPs,'
            "Question type\nQ01,a,b,c,Yes,d\n"
        )


def test_settings_come_from_the_api_env(tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        '# comment\nINTERNAL_SECRET="s3"\nGOOGLE_SERVICE_ACCOUNT_FILE=secrets/k.json\n'
        "SOP_TEST_SET_ID=sheet\n\nGEMINI_API_KEY='g'\n",
        encoding="utf-8",
    )
    assert read_env(env)["INTERNAL_SECRET"] == "s3"
    config = Config.load(env, "http://localhost:8080/")
    assert config.api_url == "http://localhost:8080" and config.gemini_api_key == "g"
    assert config.service_account_file == str(tmp_path / "secrets/k.json")
    assert config.anthropic_model == "claude-haiku-5-5"


# A run


def test_a_run_scores_every_question_and_writes_the_report(world, tmp_path):
    path, logged = score(world, tmp_path)
    assert path.name.endswith("-gemini-embedding-001.md")
    stem = path.name[: -len(".md")]
    assert (tmp_path / f"{stem}-test-set.csv").read_bytes() == world.csv.encode()
    data = json.loads((tmp_path / f"{stem}.json").read_text(encoding="utf-8"))
    q = {x["id"]: x for x in data["questions"]}
    assert q["Q01"]["found_any"] and q["Q01"]["cited_any"] and q["Q01"]["verdict"] == "correct"
    assert q["Q02"]["refused"] and q["Q02"]["verdict"] == "wrong" and q["Q02"]["judge"] == "rule"
    assert not q["Q02"]["found_any"]
    assert q["Q03"]["refused"] and q["Q03"]["verdict"] is None  # not judged
    assert not q["Q04"]["refused"]
    assert [m["value"] for m in data["measures"]] == [
        "1 of 2 (50%)",
        "1 of 2 (50%)",
        "1 of 2",
        "1 of 2",
        "1 of 2 (50%)",
    ]
    assert data["run"]["answer_model"] == "claude"

    # Only answerable, answered questions are judged: one Gemini request.
    [judged] = world.calls("generativelanguage.googleapis.com")
    sent = json.loads(judged.content)
    assert "Expected answer:\nThe Controller." in sent["contents"][0]["parts"][0]["text"]
    assert sent["generationConfig"]["responseJsonSchema"]["required"] == ["verdict", "reason"]

    report = path.read_text(encoding="utf-8")
    assert "| Unanswerable questions refused | 1 of 2 | 1 or more | yes |" in report
    assert "- Answerable: 0.23 to 0.30" in report and "- Not answerable: 0.38 to 0.40" in report
    assert "## Misses (2)" in report and "### Q02" in report and "### Q04" in report
    assert "> You get 12 weeks [HR-01 §2]." in report
    assert "### Q01" not in report
    assert any(line.startswith("Report: ") for line in logged)


def test_only_some_questions(world, tmp_path):
    score(world, tmp_path, only={"Q01"})
    asked = world.calls("api.test", "/assistant/ask")
    assert [json.loads(r.content)["question"] for r in asked] == ["Who approves $3,200?"]


def test_no_index_or_no_api_stops_plainly(world, tmp_path):
    world.active = None
    with pytest.raises(ApiError, match="no SOP index"):
        score(world, tmp_path)

    def down(request):
        raise httpx.ConnectError("refused")

    http = httpx.Client(transport=httpx.MockTransport(down))
    judges = Judges([])
    with pytest.raises(ApiError, match="Could not reach the API"):
        run(CONFIG, http, lambda: "t", judges, tmp_path)


def test_a_failed_answer_is_a_miss_and_not_judged(world, tmp_path):
    world.answers["Who approves $3,200?"] = [{"type": "error", "message": "Gemini is busy."}]
    path, logged = score(world, tmp_path, only={"Q01"})
    assert "ERROR Gemini is busy." in logged[1]
    assert world.calls("generativelanguage.googleapis.com") == []
    assert "- Error: Gemini is busy." in path.read_text(encoding="utf-8")


# The judge


def test_gemini_busy_is_retried_after_the_delay_it_asks_for(world):
    slept = []
    busy = {"error": {"details": [{"retryDelay": "7s"}]}}
    world.gemini_queue += [httpx.Response(429, json=busy), {"verdict": "partly", "reason": "r"}]
    judge = GeminiJudge(client(world), "gemini-key", "gemini-flash", slept.append)
    assert judge("q", "e", "a").verdict == "partly"
    assert slept == [8.0]


def test_claude_judges_when_gemini_cant(world):
    world.gemini_queue += [httpx.Response(503, json={})] * 6
    world.claude_queue += [{"verdict": "wrong", "reason": "Wrong person."}]
    judges = make_judges(CONFIG, client(world), "gemini", no_sleep)
    j = judges("q", "e", "a")
    assert (j.verdict, j.judge) == ("wrong", "claude-haiku-5-5")
    [sent] = world.calls("api.anthropic.com")
    body = json.loads(sent.content)
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert sent.headers["x-api-key"] == "claude-key"


def test_a_reply_without_a_verdict_is_a_judge_error(world):
    world.claude_queue += [{"verdict": "maybe", "reason": ""}]
    with pytest.raises(JudgeError, match="gave no verdict"):
        ClaudeJudge(client(world), "claude-key", "claude-haiku-5-5", no_sleep)("q", "e", "a")


def test_the_chosen_judge_needs_its_key(world):
    config = Config(**{**CONFIG.__dict__, "anthropic_api_key": ""})
    with pytest.raises(JudgeError, match="No key for the claude judge"):
        make_judges(config, client(world), "claude")
    assert [j.name for j in make_judges(config, client(world), "gemini").judges] == ["gemini-flash"]


# Targets


def test_targets():
    from sopeval.client import Answer
    from sopeval.judge import Judgment
    from sopeval.testset import Question

    def q(n, answerable):
        sections = frozenset({("FIN-01", 2)}) if answerable else frozenset()
        return Question(f"Q{n}", "q", "e", "s", sections, answerable, "t", "d")

    unanswerable = [Result(q(i, False), None, Answer(refused=i != 0)) for i in range(9)]
    met = {m.name: m.met for m in measures(unanswerable)}
    assert met["Unanswerable questions refused"]  # 8 of 9
    unanswerable[1].answer.refused = False
    assert not {m.name: m.met for m in measures(unanswerable)}["Unanswerable questions refused"]

    good = Judgment("correct", "", "j")
    answerable = [Result(q(i, True), None, Answer(cited=["FIN-01 §2"]), good) for i in range(20)]
    for r in answerable[:3]:
        r.judgment = Judgment("partly", "", "j")
    by = {m.name: m for m in measures(answerable)}
    assert by["Correct answers (judged)"].value == "17 of 20 (85%)"
    assert by["Correct answers (judged)"].met
    assert by["Right section cited (any expected section cited)"].met
    assert not by["Right section found (any expected section in the 6)"].met  # no search


def test_a_timeout_on_one_question_is_recorded_and_the_run_goes_on(world, tmp_path):
    real = world.__call__

    def slow(request):
        body = request.content and json.loads(request.content)
        if request.url.path == "/assistant/search" and body["question"] == "Dress code?":
            raise httpx.ReadTimeout("timed out")
        if request.url.path == "/assistant/ask" and body["question"] == "Parental leave?":
            raise httpx.ReadTimeout("timed out")
        return real(request)

    http = httpx.Client(transport=httpx.MockTransport(slow))
    judges = make_judges(CONFIG, http, "gemini", no_sleep)
    path = run(CONFIG, http, lambda: "drive-token", judges, tmp_path, log=lambda line: None)
    data = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    q = {x["id"]: x for x in data["questions"]}
    assert "ReadTimeout" in q["Q03"]["error"] and q["Q03"]["found"] is None
    assert "ReadTimeout" in q["Q04"]["error"]
    assert q["Q01"]["verdict"] == "correct"  # the others were still scored
