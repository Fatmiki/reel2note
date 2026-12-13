import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
import yaml

from reel2note import pipeline
from reel2note.config import Cleanup, load
from reel2note.transcribe import Transcript


URL = "https://www.instagram.com/reel/Example/"
METADATA = {"channel": "Example Studio", "caption": "Meet Aurora Tools"}
CORRECTED = "Meet aurorra from Example Studio today"
CLEANED = "Meet Aurora from Example Studio today."


@pytest.fixture
def endpoint(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    mock = SimpleNamespace(
        requests=[], status=200, content=CLEANED, finish="stop", stall=False,
    )
    release = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            mock.requests.append((self.path, self.headers.get("Authorization"), body))
            if mock.stall:
                release.wait(2)
                return
            response = json.dumps({"choices": [{
                "message": {"content": mock.content}, "finish_reason": mock.finish,
            }]}).encode()
            self.send_response(mock.status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(response)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        mock.base_url = f"http://127.0.0.1:{server.server_port}"
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield mock
        finally:
            release.set()
            server.shutdown()
            thread.join()


@pytest.fixture
def file_note(tmp_path, monkeypatch):
    def download(url, directory):
        media = directory / "media.m4a"
        media.touch()
        return media, METADATA.copy()

    def run_worker(command, timeout, directory):
        pipeline.worker(*command[3:])

    monkeypatch.setattr(pipeline, "download", download)
    monkeypatch.setattr(pipeline, "transcribe", lambda *_: Transcript(
        "Meet aurorra from example stoo today", "en", 1, "test",
    ))
    monkeypatch.setattr(pipeline, "run_worker", run_worker)
    (tmp_path / "corrections.yaml").write_text("example stoo: Example Studio\n")

    def file_with(**settings):
        config_file = tmp_path / "config.yaml"
        config_file.write_text(yaml.safe_dump({
            "output_dir": str(tmp_path / "notes"),
            "state_path": str(tmp_path / "seen.json"),
            **settings,
        }))
        config = load(config_file)
        result = pipeline.Batch(config, config_file).add(URL)
        assert result.status == "FILED"
        note = next(config.output_dir.rglob("*.md")).read_text()
        return yaml.safe_load(note.split("---", 2)[1]), note

    return file_with


def summary_settings(endpoint):
    return {"base_url": endpoint.base_url + "/v1", "model": "shared-model",
            "api_key_env": "TEST_CLEANUP_KEY"}


def test_cleanup_is_off_by_default(file_note, endpoint):
    assert Cleanup() == Cleanup(enabled=False, max_tokens=1500, timeout_seconds=60)
    fields, note = file_note(summary=summary_settings(endpoint))
    assert not endpoint.requests
    assert not any(key.startswith("cleanup_") for key in fields)
    assert "## Raw transcript" not in note
    assert note.endswith(f"## Transcript\n\n{CORRECTED}\n")


@pytest.mark.parametrize("authenticated", [False, True])
def test_cleanup_inherits_summary_settings(file_note, endpoint, monkeypatch, authenticated):
    monkeypatch.delenv("TEST_CLEANUP_KEY", raising=False)
    if authenticated:
        monkeypatch.setenv("TEST_CLEANUP_KEY", "mock-value")
    fields, note = file_note(summary=summary_settings(endpoint), cleanup={"enabled": True})
    [(path, auth, body)] = endpoint.requests
    assert path == "/v1/chat/completions"
    assert auth == ("Bearer mock-value" if authenticated else None)
    assert body["model"] == "shared-model"
    assert body["max_tokens"] == 1500
    assert body["temperature"] == 0
    assert json.loads(body["messages"][1]["content"]) == {
        "author": METADATA["channel"], "caption": METADATA["caption"], "transcript": CORRECTED,
    }
    assert fields["cleanup_status"] == "ok"
    assert fields["cleanup_model"] == "shared-model"
    assert fields["cleanup_seconds"] >= 0
    assert fields["corrections_applied"] == 1
    assert note.endswith(
        f"## Transcript\n\n{CLEANED}\n\n## Raw transcript\n\n"
        f"<details><summary>Raw transcript</summary>\n\n{CORRECTED}\n\n</details>\n"
    )


def test_cleanup_overrides_summary_settings(file_note, endpoint, monkeypatch):
    monkeypatch.setenv("TEST_CLEANUP_OVERRIDE_KEY", "override-value")
    fields, _ = file_note(summary=summary_settings(endpoint), cleanup={
        "enabled": True, "base_url": endpoint.base_url + "/override/",
        "model": "override-model", "api_key_env": "TEST_CLEANUP_OVERRIDE_KEY", "max_tokens": 321,
    })
    [(path, auth, body)] = endpoint.requests
    assert path == "/override/chat/completions"
    assert auth == "Bearer override-value"
    assert body["model"] == fields["cleanup_model"] == "override-model"
    assert body["max_tokens"] == 321


@pytest.mark.parametrize(("changes", "status", "reason"), [
    ({"status": 503}, "failed", "HTTP 503"),
    ({"stall": True}, "failed", "request timed out"),
    ({"content": "  "}, "rejected", "empty transcript"),
    ({"content": "Here is the cleaned transcript: " + CLEANED}, "rejected", "added commentary"),
    ({"content": "Sure, " + CLEANED}, "rejected", "added commentary"),
    ({"content": "```text\nSure, " + CLEANED + "\n```"}, "rejected", "added commentary"),
    ({"content": "```\n" + CLEANED + "\n```"}, "rejected", "code fences"),
    ({"finish": "length"}, "rejected", "truncated"),
    ({"content": CLEANED * 6}, "rejected", "word count"),
    ({"content": "Meet Aurora."}, "rejected", "word count"),
])
def test_cleanup_falls_back(file_note, endpoint, capsys, changes, status, reason):
    vars(endpoint).update(changes)
    timeout = 0.1 if endpoint.stall else 2
    fields, note = file_note(summary=summary_settings(endpoint), cleanup={
        "enabled": True, "timeout_seconds": timeout,
    })
    assert len(endpoint.requests) == 1
    assert fields["cleanup_status"] == status
    assert fields["cleanup_model"] == "shared-model"
    assert note.count(CORRECTED) == 2
    assert f"## Transcript\n\n{CORRECTED}" in note
    assert CLEANED not in note
    warning = capsys.readouterr().err.strip()
    assert warning.startswith(f"WARNING transcript clean-up {status}: ")
    assert reason in warning


def test_cleanup_without_endpoint(file_note, capsys):
    fields, note = file_note(cleanup={"enabled": True})
    assert fields["cleanup_status"] == "disabled-no-endpoint"
    assert fields["cleanup_model"] == ""
    assert note.count(CORRECTED) == 2
    assert "base URL or model is missing" in capsys.readouterr().err
