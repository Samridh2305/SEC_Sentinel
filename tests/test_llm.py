"""The LLM layer against a fake local Claude server: no key, no cost."""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest

from agents import supervisor
from common.config import settings
from evaluation.judge import FaithfulnessJudge
from exceptions.custom_exceptions import ServiceException
from generation.llm import build_chat_model, generate_text

USAGE = {"input_tokens": 100, "output_tokens": 20}


class FakeClaude(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        request = json.loads(body)
        self.server.requests.append(request)

        if self.server.status != 200:
            error = {"type": "invalid_request_error",
                     "message": self.server.text}
            return self._send("application/json", json.dumps(
                {"type": "error", "error": error}
            ))

        message = {
            "id": "msg_1", "type": "message", "role": "assistant",
            "model": request["model"], "stop_sequence": None,
        }
        thinking = {"type": "thinking", "thinking": "", "signature": "s"}
        if not request.get("stream"):
            content = [thinking]
            if self.server.text:
                content.append({"type": "text", "text": self.server.text})
            return self._send("application/json", json.dumps(message | {
                "content": content, "usage": USAGE,
                "stop_reason": self.server.stop_reason,
            }))

        events = [
            {"type": "message_start", "message": message | {
                "content": [], "stop_reason": None,
                "usage": USAGE | {"output_tokens": 0}}},
            {"type": "content_block_start", "index": 0,
             "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 0,
             "delta": {"type": "text_delta", "text": self.server.text}},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "usage": USAGE,
             "delta": {"stop_reason": self.server.stop_reason,
                       "stop_sequence": None}},
            {"type": "message_stop"},
        ]
        self._send("text/event-stream", "".join(
            f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events
        ))

    def _send(self, content_type, body):
        self.send_response(self.server.status)
        self.send_header("Content-Type", content_type)
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):
        pass


@pytest.fixture
def claude(monkeypatch):
    server = HTTPServer(("127.0.0.1", 0), FakeClaude)
    server.requests, server.status = [], 200
    server.text, server.stop_reason = "", "end_turn"
    server.url = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-key")
    Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def make_llm(claude, **options):
    return build_chat_model(
        anthropic_api_url=claude.url, max_retries=0, **options
    )


def test_text_reply_skips_thinking_blocks(claude):
    claude.text = "Net income was $132,175 million."
    assert generate_text(make_llm(claude), "Rules", "Q") == claude.text
    assert claude.requests[0]["system"] == "Rules"


@pytest.mark.parametrize("text, stop_reason", [
    ("", "refusal"), ("Net income was", "max_tokens"), ("", "end_turn"),
])
def test_unusable_replies_are_errors(claude, text, stop_reason):
    claude.text, claude.stop_reason = text, stop_reason
    with pytest.raises(ServiceException):
        generate_text(make_llm(claude), "Rules", "Q")


def test_api_errors_become_service_errors(claude):
    claude.status, claude.text = 400, "Your credit balance is too low"
    with pytest.raises(ServiceException):
        generate_text(make_llm(claude), "Rules", "Q")


def test_missing_credentials_are_a_service_error(
    claude, monkeypatch, tmp_path
):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", None)
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
                 "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    # Hide a real `ant auth login` sign-in on this machine.
    monkeypatch.setenv("ANTHROPIC_CONFIG_DIR", str(tmp_path))
    with pytest.raises(ServiceException):
        generate_text(make_llm(claude), "Rules", "Q")
    assert claude.requests == []


def test_supervisor_returns_the_chosen_agent(claude, monkeypatch):
    claude.text = (
        '{"tasks": [{"agent": "COMPARISON", "question": "Reworded?"}]}'
    )
    monkeypatch.setattr(supervisor, "supervisor_llm", make_llm(claude))
    [task] = supervisor.supervisor_node({"query": "What changed?"})["tasks"]
    assert (task.agent, task.question) == ("COMPARISON", "What changed?")
    assert "format" in claude.requests[0]["output_config"]


def test_judge_counts_claims_and_tokens(claude):
    def claim(text, verdict):
        return {"claim": text, "evidence": [], "reasoning": "",
                "verdict": verdict}

    claude.text = json.dumps({"claims": [
        claim("right", "supported"), claim("wrong", "contradicted"),
    ]})
    judge = FaithfulnessJudge()
    judge.llm = make_llm(claude, streaming=True)

    # In parallel, to check that each job counts only its own tokens.
    for result in judge.judge_all([("Q", "A", "S")] * 3):
        assert result["claims"] == 2
        assert result["supported"] == ["right"]
        assert result["unsupported"][0]["claim"] == "wrong"
        assert result["tokens"] == 120


def test_judge_reports_the_real_cause_of_a_failure(claude):
    claude.status, claude.text = 400, "Your credit balance is too low"
    judge = FaithfulnessJudge()
    judge.llm = make_llm(claude, streaming=True)
    assert "credit balance" in judge.judge_all([("Q", "A", "S")])[0]["error"]
