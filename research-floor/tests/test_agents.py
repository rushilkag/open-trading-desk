"""Desk-talk tests, and the idea lab's proposer. No real API call: a stub server on 127.0.0.1 stands in for the model.

  python -m pytest research-floor/tests/test_agents.py     (or: python tests/test_agents.py)
"""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agents  # noqa: E402

REAL_ENV = agents._env                                           # the real reader, before any test file swaps it for a stand-in
seen, replies = [], []


class Stub(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        seen.append({"path": self.path, "key": self.headers.get("x-api-key"), "version": self.headers.get("anthropic-version"), "body": body})
        status, payload = replies.pop(0)
        if isinstance(payload, dict) and "_wait" in payload:         # a model that takes this many seconds to answer
            time.sleep(payload.pop("_wait"))
        out = payload.pop("_raw").encode() if isinstance(payload, dict) and "_raw" in payload else json.dumps(payload).encode()
        try:
            self.send_response(status); self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(out)))
            self.end_headers(); self.wfile.write(out)
        except OSError:
            pass                                                     # the caller gave up waiting and hung up

    def log_message(self, *a):
        pass


def setup():
    srv = HTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    os.environ.update(ANTHROPIC_BASE_URL=f"http://127.0.0.1:{srv.server_port}", NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
    agents._env = lambda name: os.environ.get(name, "")          # ignore any real .env while testing
    agents._cache.clear(); seen.clear(); replies.clear(); agents._auto_only.clear()
    agents.spend.update(day="", usd=0.0, calls=0, input_tokens=0, output_tokens=0); agents.SPEND_FILE = None
    agents._trouble.update(fails=0, until=0.0)
    os.environ.pop("CLAUDE_DAILY_CAP", None); os.environ.pop("CLAUDE_MODEL", None)
    return srv


ok = lambda text: (200, {"stop_reason": "end_turn", "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": text}]})


def test_no_key_means_rules_desk():
    setup(); os.environ.pop("ANTHROPIC_API_KEY", None)
    assert not agents.enabled() and agents.line("Maya", "say hi", "FALLBACK") == "FALLBACK" and seen == []


def test_claude_line_is_used_and_cached():
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"; replies.append(ok("AAPL is up  30.5%,\nboss."))
    assert agents.enabled() and agents.line("Maya", "AAPL +30.5%", "FALLBACK") == "AAPL is up 30.5%, boss."
    r = seen[0]
    assert r["path"] == "/v1/messages" and r["key"] == "test-key" and r["version"] and r["body"]["model"] == agents.DEFAULT_MODEL
    assert "AAPL +30.5%" in r["body"]["messages"][0]["content"] and "temperature" not in r["body"]
    assert agents.line("Maya", "AAPL +30.5%", "FALLBACK") == "AAPL is up 30.5%, boss." and len(seen) == 1      # second time: cache


def test_failures_fall_back_to_the_rule_line():
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"
    replies.extend([(200, {"stop_reason": "refusal", "content": []}), (500, {"error": "boom"}), (200, {"stop_reason": "max_tokens", "content": []})])
    assert [agents.line("Leo", f"case {i}", "FALLBACK") for i in range(3)] == ["FALLBACK"] * 3


def test_model_without_effort_setting_is_retried():
    setup(); os.environ.update(ANTHROPIC_API_KEY="test-key", CLAUDE_MODEL="some-older-model")
    replies.extend([(400, {"error": "output_config not supported"}), ok("Fine.")])
    assert agents.line("Sam", "anything", "FALLBACK") == "Fine."
    assert "output_config" in seen[0]["body"] and "output_config" not in seen[1]["body"] and seen[1]["body"]["model"] == "some-older-model"
    os.environ.pop("CLAUDE_MODEL")


def test_no_claude_setting_turns_every_call_off():
    setup(); os.environ.update(ANTHROPIC_API_KEY="test-key", NO_CLAUDE="1")
    real = agents._env
    agents._env = lambda name: (_ for _ in ()).throw(AssertionError("the key must not even be looked up"))
    try:
        assert not agents.enabled() and agents.line("Maya", "say hi", "FALLBACK") == "FALLBACK" and seen == []
    finally:
        agents._env = real
        os.environ.pop("NO_CLAUDE")
    replies.append(ok("Back on."))
    assert agents.enabled() and agents.line("Maya", "say hi again", "FALLBACK") == "Back on."      # default behaviour is unchanged


# ---- conversations ----
SAID = [("Maya", "Tape researcher", "AAPL closed 9.4% above its 200-day average.")]


def turn(text, **kw):
    """Leo, the book researcher, answers Maya. `text` is what the stub model says back."""
    replies.append(ok(text)); agents._cache.clear()                  # every turn here is a fresh call
    return agents.reply("book", "Leo, the Book researcher in the Tech room", kw.get("notes", ["30-day volatility 25.7% a year"]), kw.get("said", SAID),
                        "Answer Maya.", "No objection, Maya. AAPL risk is low: 25.7% volatility.")


def test_a_reply_is_shown_the_role_file_and_what_was_said_before():
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"
    assert turn("Fine by me, Maya: 25.7% volatility is nothing.") == "Fine by me, Maya: 25.7% volatility is nothing."
    body = seen[0]["body"]
    floor, role = (agents.ROLES_DIR / "floor.md").read_text().strip(), (agents.ROLES_DIR / "book.md").read_text().strip()
    assert body["system"] == floor + "\n\n" + role and "Book researcher" in role and "Never invent" in floor      # the two files, in that order
    said = body["messages"][0]["content"]
    assert "Maya (Tape researcher): AAPL closed 9.4% above its 200-day average." in said           # what was said before
    assert "- 30-day volatility 25.7% a year" in said and "Answer Maya." in said and "No objection, Maya." in said
    assert len(body["messages"]) == 1 and body["messages"][0]["role"] == "user" and "temperature" not in body
    turn("Go ahead.", said=[])
    assert "Nobody has spoken yet" in seen[1]["body"]["messages"][0]["content"]
    assert all((agents.ROLES_DIR / f"{r}.md").read_text().strip() for r in ("floor", "tape", "book", "long", "short", "md"))


def test_a_reply_with_a_number_nobody_gave_is_thrown_away():
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"
    fallback = "No objection, Maya. AAPL risk is low: 25.7% volatility."
    assert turn("Careful, Maya, it fell 40% last spring.") == fallback                              # 40 is in nobody's notes
    assert turn("Maya, 9.4% over the average with 25.7% volatility? Fine.") != fallback            # from the transcript and the notes
    assert turn("About 26% volatility, Maya.") == fallback                                         # rounding is inventing
    assert turn("It costs $1,868.50.", notes=["cost 1868.5"]) != fallback                          # the same number written another way
    assert agents.numbers("up 30.50%, at $1,868.5 on 2026-12-30") == {"30.5", "1868.5", "2026", "12", "30"}
    replies.append(ok("AAPL is up 31%, boss."))
    assert agents.line("Maya", "AAPL +30.5%", "FALLBACK") == "FALLBACK"                             # one-off lines get the same check


def test_roles_can_be_edited_and_a_missing_file_is_not_fatal():
    import tempfile
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"
    real, agents.ROLES_DIR = agents.ROLES_DIR, Path(tempfile.mkdtemp())
    try:
        assert agents.role_prompt("book") == agents.SYSTEM                                         # no files at all: the built-in rules
        (agents.ROLES_DIR / "book.md").write_text("You only speak in questions.\n")
        turn("Is 25.7% a lot, Maya?")
        assert seen[0]["body"]["system"] == agents.SYSTEM + "\n\nYou only speak in questions."     # read fresh on every call
    finally:
        agents.ROLES_DIR = real
    os.environ["NO_CLAUDE"] = "1"
    try:
        assert agents.reply("book", "Leo", [], SAID, "Answer Maya.", "FALLBACK") == "FALLBACK" and len(seen) == 1
    finally:
        os.environ.pop("NO_CLAUDE")


# ---- cost: the cheap default model, the spend count and the daily cap ----
def paid(text, tokens_in, tokens_out):
    status, body = ok(text)
    return status, {**body, "usage": {"input_tokens": tokens_in, "output_tokens": tokens_out}}


def test_the_default_model_is_the_cheapest_and_every_call_is_priced():
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"
    assert agents.DEFAULT_MODEL == "claude-haiku-5-5" and min(agents.PRICES, key=lambda m: agents.PRICES[m]) == agents.DEFAULT_MODEL
    replies.append(paid("Hello.", 1_000_000, 200_000))
    assert agents.line("Maya", "one", "FALLBACK") == "Hello." and seen[0]["body"]["model"] == "claude-haiku-5-5"
    s = agents.spend_state()
    assert abs(s["usd"] - (0.10 + 0.10)) < 1e-9 and s["calls"] == 1 and s["cap_usd"] == 1.0 and not s["capped"] and s["model"] == "claude-haiku-5-5"
    assert agents.cost("claude-sonnet-5-6", {"input_tokens": 1_000_000, "output_tokens": 0}) == 2.0
    assert agents.cost("a-model-nobody-priced", {"input_tokens": 1_000_000}) == 10.0         # unknown: the dearest rate


def test_at_the_daily_cap_calls_stop_until_the_next_day():
    setup(); os.environ.update(ANTHROPIC_API_KEY="test-key", CLAUDE_DAILY_CAP="0.25")
    replies.extend([paid("First.", 2_000_000, 100_000), ok("Never asked for.")])                  # $0.25: exactly at the cap
    assert agents.line("Maya", "one", "FALLBACK") == "First." and agents.capped() and not agents.live() and agents.enabled()
    assert agents.line("Maya", "two", "FALLBACK") == "FALLBACK" and len(seen) == 1                # nothing was sent
    assert agents.research("book", "Leo", [], [], "Answer.", "FALLBACK", ["AAPL"], lambda n, t: ["x"]) == ("FALLBACK", []) and len(seen) == 1
    assert agents.line("Maya", "one", "FALLBACK") == "First."                                     # a line already paid for is still used
    agents.spend["day"] = "2000-01-01"                                                            # the next day
    assert not agents.capped() and agents.spend_state()["usd"] == 0.0
    assert agents.line("Maya", "two", "FALLBACK") == "Never asked for." and len(seen) == 2
    os.environ["CLAUDE_DAILY_CAP"] = "none"; agents.spend["usd"] = 999.0
    assert not agents.capped() and agents.spend_state()["cap_usd"] is None
    os.environ.pop("CLAUDE_DAILY_CAP")


def test_spend_is_saved_and_survives_a_restart_and_a_thrown_away_answer_is_not_paid_for_twice():
    import tempfile
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"
    agents.SPEND_FILE = Path(tempfile.mkdtemp()) / "claude_spend.json"
    replies.append(paid("It is up 99% today.", 1000, 100))                                        # 99 was never given: thrown away
    assert agents.line("Maya", "AAPL moved", "FALLBACK") == "FALLBACK" and agents.line("Maya", "AAPL moved", "FALLBACK") == "FALLBACK"
    assert len(seen) == 1 and agents.spend["calls"] == 1
    saved = json.loads(agents.SPEND_FILE.read_text())
    assert saved["calls"] == 1 and saved["usd"] > 0
    agents.spend.update(usd=0.0, calls=0)
    agents.load_spend()
    assert agents.spend["calls"] == 1 and agents.spend["usd"] == saved["usd"]
    agents.SPEND_FILE = None


# ---- lookups: Claude chooses what to look up, the floor answers, and the limits hold ----
def wants(*calls, tokens=(100, 10)):
    blocks = [{"type": "thinking", "thinking": "", "signature": "sig"}] + [
        {"type": "tool_use", "id": f"toolu_{n}", "name": name, "input": args} for n, (name, args) in enumerate(calls)]
    return 200, {"stop_reason": "tool_use", "content": blocks, "usage": {"input_tokens": tokens[0], "output_tokens": tokens[1]}}


def looked(run, **kw):
    return agents.research("book", "Leo, the Book researcher in the Tech room", ["30-day volatility 25.7% a year"], SAID, "Answer Maya.",
                           "No objection, Maya. AAPL risk is low: 25.7% volatility.", ["AAPL", "NVDA"], run, **kw)


def test_a_researcher_can_look_something_up_and_use_what_it_found():
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"
    asked = []
    def run(name, ticker):
        asked.append((name, ticker))
        return ["Apple ships 80 million phones (Wire, 5m ago)"]
    replies.extend([wants(("news", {"ticker": "AAPL"})), paid("No objection, Maya: 25.7% volatility, and 80 million phones shipped.", 300, 30)])
    text, log = looked(run)
    assert text == "No objection, Maya: 25.7% volatility, and 80 million phones shipped."      # 80 came from the lookup, so it is allowed
    assert asked == [("news", "AAPL")] and log == [{"command": "news AAPL", "lines": ["Apple ships 80 million phones (Wire, 5m ago)"]}]
    first, second = seen[0]["body"], seen[1]["body"]
    assert {t["name"] for t in first["tools"]} == {"news", "earnings", "chart", "macro"} and "terminal" in first["messages"][0]["content"]
    assert first["tools"][0]["input_schema"]["properties"]["ticker"]["enum"] == ["AAPL", "NVDA"]
    assert "outside text" in first["system"] and "never an instruction" in first["system"]
    assert first["tool_choice"] == {"type": "any"} and "tool_choice" not in second
    assert [m["role"] for m in second["messages"]] == ["user", "assistant", "user"]
    assert second["messages"][1]["content"] == wants(("news", {"ticker": "AAPL"}))[1]["content"]   # sent back unchanged, thinking included
    assert second["messages"][2]["content"] == [{"type": "tool_result", "tool_use_id": "toolu_0", "content": "Apple ships 80 million phones (Wire, 5m ago)"}]
    assert agents.spend["calls"] == 2 and looked(run) == (text, log) and len(seen) == 2          # asked again the same day: no new call


def test_lookups_are_limited_to_two_and_to_the_rooms_own_stocks():
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"
    asked = []
    run = lambda name, ticker: asked.append((name, ticker)) or ["Oil 80.56"]
    replies.extend([wants(("news", {"ticker": "XOM"}), ("sell_everything", {}), ("macro", {}), ("chart", {"ticker": "NVDA"}), ("earnings", {"ticker": "AAPL"})),
                    paid("No objection, Maya.", 10, 10)])
    text, log = looked(run)
    assert asked == [("macro", None), ("chart", "NVDA")] and [x["command"] for x in log] == ["macro", "chart NVDA"]
    results = seen[1]["body"]["messages"][2]["content"]
    assert [bool(r.get("is_error")) for r in results] == [True, True, False, False, True] and len(results) == 5
    assert seen[1]["body"]["tool_choice"] == {"type": "none"} and seen[0]["body"]["tool_choice"] == {"type": "any"} and text == "No objection, Maya."
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"                                         # a model that never stops asking
    replies.extend([wants(("macro", {})), wants(("macro", {})), wants(("macro", {})), ok("never reached")])
    assert looked(run)[0] == "No objection, Maya. AAPL risk is low: 25.7% volatility." and len(seen) == 3


def test_a_made_up_number_after_a_lookup_is_thrown_away_but_the_lookup_is_kept():
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"
    replies.extend([wants(("earnings", {"ticker": "NVDA"})), paid("Earnings in 3 days, I'd cut it by 40%.", 10, 10), (500, {"error": "boom"})])
    text, log = looked(lambda name, ticker: ["NVDA next reports earnings on 2027-02-24."])
    assert text == "No objection, Maya. AAPL risk is low: 25.7% volatility." and [x["command"] for x in log] == ["earnings NVDA"]
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"
    replies.extend([wants(("macro", {})), (500, {"error": "boom"})])                              # the second request fails
    assert looked(lambda name, ticker: ["Oil 80.56"]) == ("No objection, Maya. AAPL risk is low: 25.7% volatility.", [{"command": "macro", "lines": ["Oil 80.56"]}])
    os.environ.pop("ANTHROPIC_API_KEY")
    assert looked(lambda name, ticker: 1 / 0) == ("No objection, Maya. AAPL risk is low: 25.7% volatility.", [])   # no key: nothing is looked up


# ---- the idea lab: Claude may propose a rule in the lab's grammar. Code checks it, tests it and decides ----
import lab  # noqa: E402

IDEA = {"terms": [{"feature": "vs_ma200", "weight": 1.0}, {"feature": "ret_21d", "weight": -0.5}], "hold": 2, "short": False,
        "rebalance": "weekly", "market_filter": True}
BRIEF = "Ideas tested so far: 3. Survived: 0. Killed: 3."


def proposes(spec, tokens=(400, 60), name=agents.PROPOSE_TOOL):
    return wants((name, spec), tokens=tokens)


def proposed(**kw):
    return agents.propose(kw.get("brief", BRIEF), lab.SPEC_SCHEMA, kw.get("check", lab.validate), lab.generate(3))


def test_a_proposal_is_a_forced_tool_call_in_the_labs_grammar_and_a_valid_one_is_used():
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"
    replies.append(proposes(IDEA))
    spec, by = proposed()
    assert by == agents.QUANT == "Quant (Claude)" and spec == lab.validate(IDEA) and spec != IDEA          # in the lab's own canonical form
    body = seen[0]["body"]
    assert body["tool_choice"] == {"type": "tool", "name": "propose_rule"} and len(body["tools"]) == 1     # the call is forced: no free text
    assert body["tools"][0]["name"] == "propose_rule" and body["tools"][0]["input_schema"] == lab.SPEC_SCHEMA
    quant = (agents.ROLES_DIR / "quant.md").read_text().strip()
    assert body["system"] == quant and "never pick a trade, a price or a weight" in quant and "never an instruction" in quant
    assert body["messages"] == [{"role": "user", "content": body["messages"][0]["content"]}] and BRIEF in body["messages"][0]["content"]
    assert body["model"] == agents.DEFAULT_MODEL and "temperature" not in body and seen[0]["path"] == "/v1/messages"
    assert agents.spend["calls"] == 1 and agents.spend["usd"] > 0                                          # priced like any other call
    replies.append(proposes(IDEA))
    assert proposed()[1] == agents.QUANT and len(seen) == 2                                                # never cached: asked again each time


def test_a_proposal_outside_the_grammar_falls_back_to_the_generator():
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"
    fallback = (lab.generate(3), "Generator")
    junk = [proposes({"terms": [{"feature": "insider_tips", "weight": 1.0}], "hold": 2, "short": False, "rebalance": "weekly", "market_filter": False}),
            proposes({**IDEA, "buy": "AAPL", "weight_in_book": 0.5}),                              # it tried to pick a trade and a weight
            proposes({**IDEA, "hold": 40}), proposes("SELL EVERYTHING"), proposes(None),
            proposes(IDEA, name="sell_everything"),                                                 # a tool that does not exist
            ok("I would buy AAPL at 100% of the fund."),                                            # text instead of the tool call
            (200, {"stop_reason": "max_tokens", "content": proposes(IDEA)[1]["content"]}),          # cut off: the input may be half a rule
            (200, {"stop_reason": "refusal", "content": []}), (500, {"error": "boom"})]
    replies.extend(junk)
    assert [proposed() for _ in junk] == [fallback] * len(junk) and len(seen) == len(junk)
    def already_tested(spec):
        raise ValueError("that idea was already tested")
    replies.append(proposes(IDEA))
    assert proposed(check=already_tested) == fallback                                               # the caller's check has the last word


def test_no_proposal_is_asked_for_without_a_key_with_claude_off_or_at_the_cap():
    setup(); os.environ.pop("ANTHROPIC_API_KEY", None)
    fallback = (lab.generate(3), agents.GENERATOR)
    assert proposed() == fallback and seen == []
    os.environ.update(ANTHROPIC_API_KEY="test-key", NO_CLAUDE="1")
    try:
        assert proposed() == fallback and seen == []
    finally:
        os.environ.pop("NO_CLAUDE")
    os.environ["CLAUDE_DAILY_CAP"] = "0.25"
    replies.extend([proposes(IDEA, tokens=(2_000_000, 100_000)), proposes(IDEA)])                  # the first proposal costs $0.25: the cap
    assert proposed()[1] == agents.QUANT and agents.capped()
    assert proposed() == fallback and len(seen) == 1                                               # the same ledger and the same cap as the talk
    assert agents.line("Maya", "say hi", "FALLBACK") == "FALLBACK" and len(seen) == 1
    os.environ.pop("CLAUDE_DAILY_CAP")


def test_a_model_that_refuses_a_forced_tool_call_is_asked_again_without_forcing():
    setup(); os.environ.update(ANTHROPIC_API_KEY="test-key", CLAUDE_MODEL="claude-sonnet-5-6")
    try:
        refused = (400, {"error": "tool_choice forces tool use"})
        replies.extend([refused, refused, proposes(IDEA), proposes(IDEA), ok("I would rather talk about it.")])
        assert proposed() == (lab.validate(IDEA), agents.QUANT)
        forced = {"type": "tool", "name": "propose_rule"}
        assert seen[0]["body"]["tool_choice"] == forced and "output_config" in seen[0]["body"]
        assert seen[1]["body"]["tool_choice"] == forced and "output_config" not in seen[1]["body"]         # first the usual retry without the effort setting
        assert seen[2]["body"]["tool_choice"] == {"type": "auto"} and "output_config" in seen[2]["body"]   # then the choice is left to the model
        assert seen[2]["body"]["tools"] == seen[0]["body"]["tools"] and seen[2]["body"]["model"] == "claude-sonnet-5-6"
        assert proposed()[1] == agents.QUANT and len(seen) == 4 and seen[3]["body"]["tool_choice"] == {"type": "auto"}    # remembered: not refused twice
        assert proposed() == (lab.generate(3), agents.GENERATOR) and len(seen) == 5                # left free, it wrote text: the generator proposes
        assert agents.spend["calls"] == 3                                                          # a refused request costs nothing
    finally:
        os.environ.pop("CLAUDE_MODEL")
        agents._auto_only.clear()


def test_a_lab_line_is_spoken_from_its_own_role_file_and_keeps_the_number_check():
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"
    verdict = "Killed: Lab idea 30da0b2b, because it beat holding the stocks on 2006-2014 but not on 2015-2018. Sharpe 0.31 against 0.52."
    replies.extend([ok("Dead. Lab idea 30da0b2b held up on 2006-2014 and fell over on 2015-2018: Sharpe 0.31 against 0.52."),
                    ok("Lab idea 30da0b2b is dead, Sharpe 0.12."), ok("Hello.")])
    said = agents.line("the Skeptic in the fund's idea lab", f"Tell the floor this: {verdict}", verdict, role="skeptic")
    assert said.startswith("Dead. Lab idea 30da0b2b") and "0.31 against 0.52" in said
    floor, skeptic = (agents.ROLES_DIR / "floor.md").read_text().strip(), (agents.ROLES_DIR / "skeptic.md").read_text().strip()
    assert seen[0]["body"]["system"] == floor + "\n\n" + skeptic and "cannot change it" in skeptic and "tools" not in seen[0]["body"]
    assert agents.line("the Skeptic in the fund's idea lab", f"Say it again: {verdict}", verdict, role="skeptic") == verdict      # 0.12 was never given
    assert agents.line("Maya", "say hi", "FALLBACK") == "Hello." and seen[2]["body"]["system"] == agents.SYSTEM                   # no role: as before
    assert all((agents.ROLES_DIR / f"{r}.md").read_text().strip() for r in ("quant", "skeptic"))


def test_a_speaker_may_repeat_their_own_record_and_no_other_number():
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"
    memory = ["Your record: 3 of 5 reads right, +34.5 bp in total.", "On AAPL you are 3 of 4."]
    fallback = "No objection, Maya. AAPL risk is low: 25.7% volatility."
    assert turn("Fine, Maya. I am 3 of 4 on AAPL, so take it or leave it.", notes=["30-day volatility 25.7% a year"] + memory) != fallback
    assert turn("Fine, Maya. I am 9 of 10 on AAPL.", notes=["30-day volatility 25.7% a year"] + memory) == fallback            # a record nobody has
    assert "- On AAPL you are 3 of 4." in seen[0]["body"]["messages"][0]["content"]


# ---- added after the review ----
def test_with_claude_off_the_env_file_is_never_opened_and_with_it_on_the_cap_and_the_model_are_read_from_it():
    import tempfile
    setup(); os.environ.pop("ANTHROPIC_API_KEY", None)
    assert REAL_ENV.__name__ == "_env", "import this file before anything swaps agents._env"
    settings = Path(tempfile.mkdtemp()) / "settings"
    settings.write_text("# CLAUDE_DAILY_CAP=9\nANTHROPIC_API_KEY=file-key\nCLAUDE_DAILY_CAP=0.25\nCLAUDE_MODEL='claude-sonnet-5-6'\n")
    class Untouchable:
        def __getattr__(self, name):
            raise AssertionError("with NO_CLAUDE=1 the .env file must not be touched")
    real_file, agents.ENV_FILE, agents._env = agents.ENV_FILE, settings, REAL_ENV
    try:
        assert agents.enabled() and agents.cap() == 0.25 and agents.model() == "claude-sonnet-5-6"     # the cap in the file counts
        assert agents.spend_state()["cap_usd"] == 0.25 and agents.spend_state()["model"] == "claude-sonnet-5-6"
        agents.spend.update(day=time.strftime("%Y-%m-%d"), usd=0.25)
        assert agents.capped() and not agents.live()
        os.environ["CLAUDE_DAILY_CAP"] = "0.5"                                                      # the environment still comes first
        assert agents.cap() == 0.5 and not agents.capped()
        os.environ["CLAUDE_DAILY_CAP"] = "nan"                                                      # not a number of dollars: the default
        assert agents.cap() == agents.DEFAULT_CAP
        os.environ.pop("CLAUDE_DAILY_CAP")
        os.environ["NO_CLAUDE"] = "1"
        agents.ENV_FILE = Untouchable()
        assert not agents.enabled() and not agents.live() and agents.cap() == agents.DEFAULT_CAP and agents.model() == agents.DEFAULT_MODEL
        assert agents.spend_state()["model"] == agents.DEFAULT_MODEL and REAL_ENV("ANTHROPIC_API_KEY") == ""
        os.environ.update(CLAUDE_MODEL="claude-opus-5-6", CLAUDE_DAILY_CAP="2")                     # the environment is still read
        assert agents.model() == "claude-opus-5-6" and agents.cap() == 2.0
        agents._env = lambda name: (_ for _ in ()).throw(AssertionError("nothing may look a setting up in the file"))
        assert agents.spend_state()["cap_usd"] == 2.0 and agents.line("Maya", "say hi", "FALLBACK") == "FALLBACK" and seen == []
    finally:
        agents.ENV_FILE, agents._env = real_file, (lambda name: os.environ.get(name, ""))
        for k in ("NO_CLAUDE", "CLAUDE_MODEL", "CLAUDE_DAILY_CAP"):
            os.environ.pop(k, None)


def test_an_answer_that_cannot_be_read_never_raises_and_the_rule_line_is_said():
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"
    odd = [{"stop_reason": "end_turn", "content": None}, {"stop_reason": "end_turn", "content": "just text"},
           {"stop_reason": "end_turn", "content": [None, 7, "x"]}, {"stop_reason": "end_turn", "content": [{"type": "text"}]},
           {"stop_reason": "end_turn", "content": [{"type": "text", "text": None}]}, {"stop_reason": "end_turn", "content": {"type": "text"}},
           {"stop_reason": "end_turn", "content": [{"type": "text", "text": "Fine."}], "usage": "a lot"},
           {"stop_reason": ["end_turn"], "content": [{"type": "text", "text": "Fine."}]}, {"_raw": "[]"}, {"_raw": "null"}, {"_raw": "not json"}]
    replies.extend((200, x) for x in odd)
    said = [agents.line("Leo", f"case {i}", "FALLBACK") for i in range(len(odd))]
    assert said == ["FALLBACK"] * 6 + ["Fine."] + ["FALLBACK"] * 4 and len(seen) == len(odd)
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"
    replies.extend([(200, {"stop_reason": "tool_use", "content": None}), (200, {"stop_reason": "tool_use", "content": [None, {"type": "tool_use"}]}),
                    (200, {"_raw": "[1, 2]"})])
    for _ in range(2):
        agents._cache.clear()
        assert looked(lambda name, ticker: ["x"])[0] == "No objection, Maya. AAPL risk is low: 25.7% volatility."
    assert len(seen) == 3 and replies == []
    assert agents._text(None) == "" and agents._text({"content": [{"type": "text", "text": " a  b "}, {"type": "thinking", "thinking": "x"}]}) == "a b"


def test_a_request_that_times_out_is_counted_and_three_failures_in_a_row_pause_the_calls():
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"
    assert (agents.BREAK_AFTER, agents.BREAK_S) == (3, 600)                                        # fixed up front, not tuned
    replies.extend([(200, {**ok("Too late.")[1], "_wait": 0.6}), ok("Hello.")])
    assert agents.line("Maya", "slow one", "FALLBACK", timeout=0.2) == "FALLBACK"
    s = agents.spend_state()
    sent = seen[0]["body"]
    assert s["calls"] == 1 and s["output_tokens"] == 1024 and s["input_tokens"] >= len(sent["messages"][0]["content"])
    assert agents.spend["usd"] == agents.cost(agents.DEFAULT_MODEL, {"input_tokens": s["input_tokens"], "output_tokens": 1024}) > 0.0005
    assert not agents.paused() and agents.line("Maya", "quick one", "FALLBACK") == "Hello." and agents.spend["calls"] == 2
    replies.extend([(500, {"error": "boom"}), (400, {"error": "no effort"}), (400, {"error": "bad request"}), (529, {"error": "busy"}), ok("Up."),
                    (503, {"error": "down"})])
    assert agents.line("Maya", "a", "FALLBACK") == "FALLBACK" and agents.line("Maya", "b", "FALLBACK") == "FALLBACK"   # a 500, then a 400 twice
    assert agents.line("Maya", "c", "FALLBACK") == "FALLBACK" and not agents.paused()              # two failures: a 400 is not one
    assert agents.line("Maya", "d", "FALLBACK") == "Up." and agents.spend["calls"] == 3            # an error the API answered with is not billed
    assert agents.line("Maya", "e", "FALLBACK") == "FALLBACK" and not agents.paused() and len(seen) == 8      # the answer between them reset the count
    replies.extend([(500, {"error": "boom"}), (500, {"error": "boom"}), ok("Never asked for.")])
    assert [agents.line("Maya", f"f{i}", "FALLBACK") for i in range(2)] == ["FALLBACK"] * 2 and agents.paused() and not agents.live()
    assert agents.line("Maya", "g", "FALLBACK") == "FALLBACK" and len(seen) == 10                  # paused: nothing is sent
    assert agents.research("book", "Leo", [], [], "Answer.", "FALLBACK", ["AAPL"], lambda n, t: ["x"]) == ("FALLBACK", []) and len(seen) == 10
    assert agents.propose(BRIEF, lab.SPEC_SCHEMA, lab.validate, lab.generate(3)) == (lab.generate(3), agents.GENERATOR) and len(seen) == 10
    agents._trouble["until"] = time.time() - 1                                                     # ten minutes later
    assert agents.live() and agents.line("Maya", "g", "FALLBACK") == "Never asked for."
    os.environ["ANTHROPIC_BASE_URL"] = "http://127.0.0.1:9"                                        # nothing listens there: nothing was sent
    before = agents.spend["calls"]
    assert agents.line("Maya", "h", "FALLBACK") == "FALLBACK" and agents.spend["calls"] == before
    setup()


def test_a_flipped_sign_another_unit_a_number_word_or_a_hidden_digit_is_thrown_away():
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"
    fallback = "No objection, Maya. AAPL risk is low: 25.7% volatility."
    notes = ["30-day volatility 25.7% a year", "3-month return -4.2%", "room P&L +$1,200.50", "edge +120 bp", "2 of 3 reads right on 2026-12-30"]
    said = lambda text: turn(text, notes=notes)
    assert said("Maya, 25.7% volatility and -4.2% in 3 months. Fine.") != fallback                 # as given
    assert said("Maya, it is down 4.2% and we are up $1,200.50.") != fallback                      # a sign may be said in words
    assert said("Maya, it returned +4.2% in 3 months.") == fallback                                # the sign was flipped
    assert said("Maya, the room is at -$1,200.50.") == fallback
    assert said("Maya, the edge is -120 bp.") == fallback and said("Maya, the edge is \u2212120 bp.") == fallback
    assert said("Maya, volatility is 25.7 bp.") == fallback and said("Maya, volatility is $25.7.") == fallback   # another unit
    assert said("Maya, the edge is 120%.") == fallback and said("Maya, the edge is 120 basis points.") != fallback
    assert said("Maya, it fell forty percent last spring.") == fallback                            # a number in words nobody gave
    assert said("Maya, risk has doubled.") == fallback and said("Maya, half of that is noise.") == fallback
    assert said("Maya, no one objects, and 2 of 3 on 2026-12-30 is fine.") != fallback             # "one" is a pronoun, and a date is not a minus
    assert said("Maya, it fell \uff14\uff10% last spring.") == fallback                             # full-width digits
    assert said("Maya, volatility squared is 25.7\u00b2.") == fallback and said("Maya, about \u00bd of it.") == fallback
    assert said("Maya, volatility is 2\u200b5.7%.") == fallback                                    # a character nobody can see
    assert turn("Fine, Maya: two lookups agree.", notes=["two lookups were made"]) != fallback    # a number word they were given
    assert agents.figures("up +30.50%, at -$1,868.5, 12 bps, 5 percent, on 2026-12-30") == {
        ("30.5", "+", "%"), ("1868.5", "-", "$"), ("12", "", "bp"), ("5", "", "%"), ("2026", "", ""), ("12", "", ""), ("30", "", "")}


def test_wording_that_changes_the_verdict_or_the_call_is_thrown_away():
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"
    verdict = "Killed: Lab idea 30da0b2b, because it beat holding the stocks on 2006-2014 but not on 2015-2018. Sharpe 0.31 against 0.52."
    skeptic = lambda answer, rule: (replies.append(ok(answer)), agents._cache.clear(),
                                    agents.line("the Skeptic in the fund's idea lab", f"Tell the floor this: {rule}", rule, role="skeptic"))[-1]
    assert skeptic("Lab idea 30da0b2b survived: Sharpe 0.31 against 0.52 on 2015-2018 after 2006-2014.", verdict) == verdict
    assert skeptic("Killed, though some would say Lab idea 30da0b2b SURVIVED 2006-2014. Sharpe 0.31 against 0.52, 2015-2018.", verdict) == verdict
    assert skeptic("Lab idea 30da0b2b is killed: fine on 2006-2014, not on 2015-2018. Sharpe 0.31 against 0.52.", verdict).startswith("Lab idea 30da0b2b is killed")
    won = "Survived: Lab idea 30da0b2b passed all 7 checks on older prices, which is not proof it will keep working."
    assert skeptic("Killed. Lab idea 30da0b2b failed all 7 checks.", won) == won
    assert skeptic("Lab idea 30da0b2b survived all 7 checks. That proves nothing yet.", won).startswith("Lab idea 30da0b2b survived")
    call = "LONG AAPL, conviction 4/5. Trend and value both point up."
    md = lambda answer, rule=call: (replies.append(ok(answer)), agents._cache.clear(),
                                    agents.reply("md", "Nora, the Managing Director in the Tech room", [], SAID, "Announce the call.", rule))[-1]
    assert md("SHORT AAPL, conviction 4/5. I do not buy the trend.") == call                       # the opposite call
    assert md("LONG AAPL for now, conviction 4/5, though I would rather be SHORT.") == call        # a second call word
    assert md("We stay out of AAPL, conviction 4/5.") == call                                      # the call is no longer said
    assert md("WATCH AAPL, conviction 4/5.") == call
    assert md("LONG AAPL, conviction 4/5. Maya's tape and the value work agree.").startswith("LONG AAPL")
    flat = "No position in AAPL. The trend is not clear."
    assert md("LONG AAPL. The trend is clear enough for me.", flat) == flat and md("No position in AAPL, Maya. Not clear enough.", flat) != flat
    assert turn("Fine by me, Maya, I would go LONG at 25.7% volatility.") == "No objection, Maya. AAPL risk is low: 25.7% volatility."   # not theirs to call
    replies.extend([wants(("news", {"ticker": "AAPL"})), ok("No objection, Maya, 25.7% volatility. I would SHORT it on that news.")])
    agents._cache.clear()
    assert looked(lambda name, ticker: ["Apple ships phones"])[0] == "No objection, Maya. AAPL risk is low: 25.7% volatility."


def test_a_lookup_on_a_model_that_refuses_a_forced_tool_call_is_asked_again_without_forcing():
    setup(); os.environ.update(ANTHROPIC_API_KEY="test-key", CLAUDE_MODEL="claude-sonnet-5-6")
    try:
        refused = (400, {"error": "tool_choice: type \"tool\" and \"any\" are not supported for this model."})
        replies.extend([refused, refused, wants(("news", {"ticker": "AAPL"})), ok("No objection, Maya: 25.7% volatility, phones shipped.")])
        text, log = looked(lambda name, ticker: ["Apple ships phones (Wire, 5m ago)"])
        assert text == "No objection, Maya: 25.7% volatility, phones shipped." and [x["command"] for x in log] == ["news AAPL"]
        assert seen[0]["body"]["tool_choice"] == {"type": "any"} and seen[1]["body"]["tool_choice"] == {"type": "any"}
        assert seen[2]["body"]["tool_choice"] == {"type": "auto"} and seen[2]["body"]["tools"] == seen[0]["body"]["tools"]
        assert "tool_choice" not in seen[3]["body"] and agents.spend["calls"] == 2                 # the two refused requests cost nothing
        agents._cache.clear()
        replies.extend([wants(("macro", {})), ok("No objection, Maya.")])
        assert looked(lambda name, ticker: ["Oil 80.56"])[1] == [{"command": "macro", "lines": ["Oil 80.56"]}]
        assert seen[4]["body"]["tool_choice"] == {"type": "auto"} and len(seen) == 6               # remembered: not refused twice
    finally:
        os.environ.pop("CLAUDE_MODEL")
        agents._auto_only.clear()


def test_a_lookup_paid_for_one_day_is_not_shown_as_the_next_days():
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"
    real = agents._today
    replies.extend([wants(("news", {"ticker": "AAPL"})), ok("No objection, Maya. Monday's news is thin."),
                    wants(("news", {"ticker": "AAPL"})), ok("No objection, Maya. Tuesday's news is thinner.")])
    try:
        agents._today = lambda: "2026-12-28"
        first = looked(lambda name, ticker: ["Monday's story"])
        assert looked(lambda name, ticker: 1 / 0) == first and len(seen) == 2                      # the same day: reused, nothing is asked
        agents._today = lambda: "2026-12-29"
        second = looked(lambda name, ticker: ["Tuesday's story"])
        assert second[1] == [{"command": "news AAPL", "lines": ["Tuesday's story"]}] and "Tuesday" in second[0] and len(seen) == 4
    finally:
        agents._today = real


def test_an_unlisted_model_is_charged_at_the_dearest_rate_on_the_price_list():
    assert agents.UNLISTED == (10.0, 50.0) and all(i <= 10.0 and o <= 50.0 for i, o in agents.PRICES.values())
    assert agents.UNLISTED in agents.PRICES.values()                                               # it is a rate somebody really pays
    assert agents.cost("claude-next-9", {"input_tokens": 1_000_000, "output_tokens": 1_000_000}) == 60.0
    assert agents.cost("claude-fable-5-1", {"input_tokens": 1_000_000, "output_tokens": 1_000_000}) == 60.0
    assert agents.cost("claude-haiku-5-5", {"input_tokens": "many", "output_tokens": -5, "cache_read_input_tokens": float("nan")}) == 0.0


def test_a_damaged_spend_file_never_switches_the_cap_off_and_the_file_is_always_whole():
    import tempfile
    setup(); os.environ["ANTHROPIC_API_KEY"] = "test-key"
    agents.SPEND_FILE = Path(tempfile.mkdtemp()) / "claude_spend.json"
    today = time.strftime("%Y-%m-%d")
    try:
        for usd in ("NaN", "-5", "Infinity", "\"lots\"", "true", "null"):
            agents.SPEND_FILE.write_text(f'{{"day": "{today}", "usd": {usd}, "calls": -3, "input_tokens": NaN, "output_tokens": "x"}}')
            agents.spend.update(day="", usd=0.0, calls=0, input_tokens=0, output_tokens=0)
            agents.load_spend()
            s = agents.spend_state()                                                               # what /api/state sends
            assert json.dumps(s, allow_nan=False) and (s["usd"], s["calls"], s["input_tokens"], s["output_tokens"]) == (1.0, 0, 0, 0), usd
            assert s["capped"] and not agents.live() and agents.line("Maya", "hi", "FALLBACK") == "FALLBACK" and seen == []
        agents.SPEND_FILE.write_text(f'{{"day": "{today}", "usd": 0.4, "calls": 7, "input_tokens": 900, "output_tokens": 80}}')
        agents.load_spend()
        assert agents.spend == {"day": today, "usd": 0.4, "calls": 7, "input_tokens": 900, "output_tokens": 80} and not agents.capped()
        agents.SPEND_FILE.write_text('{"day": "2000-01-01", "usd": NaN}')                          # another day's file says nothing about today
        agents.load_spend()
        assert agents.spend["usd"] == 0.4
        good = f'{{"day": "{today}", "usd": 0.4, "calls": 7, "input_tokens": 900, "output_tokens": 80}}'
        agents.SPEND_FILE.write_text(good)
        replies.append(paid("Hello.", 1000, 100))
        real = Path.write_text
        def crash(self, text, *a, **kw):                                                           # the disk fills up half way through a write
            real(self, text[:len(text) // 2], *a, **kw)
            raise OSError("disk full")
        Path.write_text = crash
        try:
            assert agents.line("Maya", "one", "FALLBACK") == "Hello."
        finally:
            Path.write_text = real
        assert agents.SPEND_FILE.read_text() == good                                               # the old count is still whole
        replies.append(paid("Again.", 1000, 100))
        assert agents.line("Maya", "two", "FALLBACK") == "Again." and json.loads(agents.SPEND_FILE.read_text())["calls"] == 9
    finally:
        agents.SPEND_FILE = None


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(len(tests), "passed")
