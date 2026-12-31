"""Desk-talk tests. No real API call: a stub server on 127.0.0.1 stands in for the model.

  python -m pytest research-floor/tests/test_agents.py     (or: python tests/test_agents.py)
"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agents  # noqa: E402

seen, replies = [], []


class Stub(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        seen.append({"path": self.path, "key": self.headers.get("x-api-key"), "version": self.headers.get("anthropic-version"), "body": body})
        status, payload = replies.pop(0)
        out = json.dumps(payload).encode()
        self.send_response(status); self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(out)))
        self.end_headers(); self.wfile.write(out)

    def log_message(self, *a):
        pass


def setup():
    srv = HTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    os.environ.update(ANTHROPIC_BASE_URL=f"http://127.0.0.1:{srv.server_port}", NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
    agents._env = lambda name: os.environ.get(name, "")          # ignore any real .env while testing
    agents._cache.clear(); seen.clear(); replies.clear()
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


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(len(tests), "passed")
