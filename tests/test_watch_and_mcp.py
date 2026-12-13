import json
import sys
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from reel2note import cli, pipeline, watch
from reel2note.config import Account, load
from reel2note.server import NoteTools
from reel2note.transcribe import Transcript


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    path = tmp_path / "settings.yaml"
    path.write_text(yaml.safe_dump({
        "output_dir": str(tmp_path / "notes"), "state_path": str(tmp_path / "seen.json"),
        "rate_limit_seconds": 0, "watch": [
            {"platform": "instagram", "handle": name} for name in ("example_one", "example_two")
        ] + [{"platform": "youtube", "handle": "example_video", "folder": "saved", "tags": ["demo"]}]
    }))
    monkeypatch.setenv("REEL2NOTE_CONFIG", str(path))
    return path


@pytest.fixture
def downloads(monkeypatch):
    calls = []

    def download(url, directory):
        calls.append(url)
        media = directory / "clip.m4a"
        media.touch()
        return media, {}

    monkeypatch.setattr(pipeline, "download", download)
    monkeypatch.setattr(pipeline, "run_worker", lambda cmd, *_: pipeline.worker(*cmd[3:]))
    monkeypatch.setattr(pipeline, "transcribe", lambda *_: Transcript("Example speech", "en", 1, "test"))
    return calls


def test_watch_pipeline(config_file, downloads, capsys, monkeypatch):
    urls = [f"https://www.youtube.com/shorts/example{i}" for i in range(4)]
    def list_account(account, limit, delay):
        assert account.handle == "example_video"
        return [(url, {"description": "profile caption", "upload_date": "20200101"})
                for url in [urls[0], *urls]]

    monkeypatch.setattr(watch, "listing", list_account)
    args = ["watch", "--only", "@example_video", "--max-new", "2", "--json"]
    assert cli.main(["add", "--json", urls[0], "invalid"]) == 1
    filed, failed = map(json.loads, capsys.readouterr().out.splitlines())
    assert filed["key"] == "youtube:example0"
    assert failed["status"] == "FAILED" and failed["error"] and failed["key"] is None
    for extra, expected in [(["--dry-run"], "WOULD_FILE"), ([], "FILED")]:
        assert cli.main(args + extra) == 0
        rows = list(map(json.loads, capsys.readouterr().out.splitlines()))
        assert [r["status"] for r in rows] == ["SKIPPED", expected, expected]
        assert rows[0]["path"] == filed["path"]
        if extra:
            assert downloads == urls[:1]
            assert len(json.loads(load(config_file).state_path.read_text())) == 1
    assert downloads == urls[:3]
    note = Path(rows[-1]["path"])
    assert note.parent.name == "saved"
    assert "profile caption" in note.read_text()
    front = yaml.safe_load(note.read_text().split("---", 2)[1])
    assert front["posted"] == "2020-01-01" and "demo" in front["tags"]


def mock_session(monkeypatch, responses):
    calls = []
    cookies = {"default": "example"}

    def request(method, url, **kwargs):
        assert not cookies and kwargs["allow_redirects"] is False
        cookies["returned"] = "example"
        calls.append((method, url, kwargs))
        return responses[len(calls) - 1]

    session = SimpleNamespace(cookies=cookies, request=request)
    context = SimpleNamespace(get_anonymous_session=lambda: nullcontext(session))
    monkeypatch.setitem(sys.modules, "instaloader", SimpleNamespace(
        Instaloader=lambda **_: nullcontext(SimpleNamespace(context=context))))
    return calls


def test_profile_nodes_and_pagination(monkeypatch):
    connection = "polaris_ordered_timeline_connection"
    def timeline(nodes, cursor):
        return {"edges": [{"node": node} for node in nodes],
                "page_info": {"has_next_page": True, "end_cursor": cursor}}
    first = timeline([{"code": "photo", "media_type": 1},
                      {"code": "CxAAAAAAAAA", "media_type": 2, "caption": {"text": "sample"}}], "next")
    page = json.dumps({"xig_user_by_username": {"id": "example", connection: first}})
    second = timeline([{"shortcode": "second", "is_video": True, "taken_at": 1577836800}], "next")
    calls = mock_session(monkeypatch, [
        SimpleNamespace(status_code=200, text=f'<script type="application/json">{page}</script>'),
        SimpleNamespace(status_code=200, json=lambda: {"data": {"node": {connection: second}}}),
    ])
    waits = []
    monkeypatch.setattr(watch.time, "sleep", waits.append)
    rows = list(watch.instagram(Account("instagram", "example_profile"), 5, 3))
    assert [url.split("/")[-2] for url, _ in rows] == ["CxAAAAAAAAA", "second"]
    assert rows[0][1]["description"] == "sample"
    assert rows[1][1]["upload_date"] == "20200101"
    assert waits == [3]
    assert [call[:2] for call in calls] == [
        ("GET", "https://www.instagram.com/example_profile/"),
        ("POST", "https://www.instagram.com/api/graphql")]
    assert json.loads(calls[1][2]["data"]["variables"])["after"] == "next"


@pytest.mark.parametrize("status", [401, 429])
def test_cooldown_and_isolation(config_file, monkeypatch, capsys, status):
    calls = mock_session(monkeypatch, [SimpleNamespace(status_code=status)])
    flat = {"entries": [{"id": "example"}]}
    monkeypatch.setattr(watch.subprocess, "run", lambda *a, **k: SimpleNamespace(
        returncode=0, stdout=json.dumps(flat)))
    assert cli.main(["watch", "--dry-run", "--json"]) == 1
    output = capsys.readouterr()
    assert len(calls) == 1
    assert output.err.count("Instagram is rate-limiting logged-out requests; try later") == 2
    assert "EXPERIMENTAL" in output.err
    assert json.loads(output.out)["key"] == "youtube:example"


@pytest.mark.parametrize("platform, tail", [("youtube", "/shorts"), ("tiktok", "@example")])
def test_flat_listing(monkeypatch, platform, tail):
    def run(cmd, **_):
        assert "--ignore-config" in cmd and "--no-cookies" in cmd and "--flat-playlist" in cmd
        assert cmd[-1].endswith(tail)
        return SimpleNamespace(returncode=0, stdout=json.dumps(
            {"entries": [None, {"id": "123"}, {"id": "unexpected/url"}]}))
    monkeypatch.setattr(watch.subprocess, "run", run)
    assert len(list(watch.listing(Account(platform, "example"), 3, 0))) == 1


def test_tiktok_failure(monkeypatch):
    monkeypatch.setattr(watch.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1))
    with pytest.raises(ValueError, match="tiktok public listing failed without cookies"):
        list(watch.listing(Account("tiktok", "example"), 3, 0))


def test_account_timeout(config_file, monkeypatch, capsys):
    config_file.write_text(config_file.read_text() + "account_timeout_seconds: 0.05\n")
    def listing(account, *_):
        if account.handle == "example_one":
            time.sleep(2)
        return []
    monkeypatch.setattr(watch, "listing", listing)
    assert cli.main(["watch"]) == 1
    err = capsys.readouterr().err
    assert "account timeout exceeded" in err and "example_two" in err


def test_mcp_tools(config_file, downloads, tmp_path):
    tools = NoteTools(load(config_file), config_file)
    result = tools.add_link("https://www.youtube.com/shorts/example", "collection")
    assert result["status"] == "FILED" and len(downloads) == 1
    paths = tools.search_notes("EXAMPLE SPEECH", 1)
    assert paths == tools.search_notes("platform: youtube", 1)
    assert paths[0].startswith("collection/")
    assert "Example speech" in tools.get_note(paths[0])
    assert tools.status() == {"seen": 1, "notes": 1}
    outside = tmp_path / "outside.md"
    outside.write_text("private example")
    (tools.root / "link.md").symlink_to(outside)
    assert tools.search_notes("private example") == []
    for path in ("../outside.md", str(outside), "link.md"):
        with pytest.raises(ValueError, match="escapes"):
            tools.get_note(path)
    with pytest.raises(ValueError, match="escapes"):
        tools.add_link("https://example.com", "..")


def test_shortcode_date():
    assert watch.shortcode_date("CxAAAAAAAAA") == "20230910"


def test_profile_request_cap(monkeypatch):
    connection = "polaris_ordered_timeline_connection"
    def page(index):
        return {"edges": [], "page_info": {"has_next_page": True, "end_cursor": str(index)}}
    html = json.dumps({"xig_user_by_username": {"id": "example", connection: page(0)}})
    responses = [SimpleNamespace(status_code=200, text=f'<script type="application/json">{html}</script>')]
    for index in range(1, 4):
        responses.append(SimpleNamespace(status_code=200, json=lambda i=index: {
            "data": {"node": {connection: page(i)}}}))
    calls = mock_session(monkeypatch, responses)
    assert list(watch.instagram(Account("instagram", "example"), 20, 0)) == []
    assert len(calls) == 4
