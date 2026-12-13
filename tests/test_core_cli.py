import json
import platform
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest
import yaml

from reel2note import cli, pipeline, summary
from reel2note.config import Config, Summary, Transcription, config_path, load
from reel2note.download import download
from reel2note.note import safe_name, write_note
from reel2note.safety import run_worker
from reel2note.sources import parse
from reel2note.transcribe import Transcript, _mlx_available, available, transcribe

URL = "https://www.instagram.com/reel/Example/"
METADATA = {
    "title": "Example: title",
    "uploader": "@example_creator",
    "uploader_url": "https://www.instagram.com/example_creator/",
    "upload_date": "20260102",
    "duration": 12,
    "description": "An example caption.",
}
TRANSCRIPT = Transcript("An example transcript.", "en", 11.5, "faster-whisper")


@pytest.fixture
def settings(tmp_path, monkeypatch):
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump({
        "output_dir": str(tmp_path / "notes"),
        "state_path": str(tmp_path / "seen.json"),
        "rate_limit_seconds": 0,
        "transcription": {"model": "tiny"},
    }))
    monkeypatch.setenv("REEL2NOTE_CONFIG", str(path))
    return path


@pytest.fixture
def worker_stubs(monkeypatch):
    calls = []

    def fake_download(url, directory):
        calls.append(url)
        media = directory / "media.m4a"
        media.write_bytes(b"example")
        return media, METADATA

    monkeypatch.setattr(pipeline, "download", fake_download)
    monkeypatch.setattr(pipeline, "transcribe", lambda *args: TRANSCRIPT)
    monkeypatch.setattr(pipeline, "run_worker", lambda command, *_: pipeline.worker(*command[3:]))
    return calls


def test_config(settings, tmp_path):
    override = tmp_path / "override"
    assert config_path() == settings
    assert config_path(override) == override
    config = load(settings, str(override), "tiny.en")
    assert config.output_dir == override
    assert config.transcription.model == "tiny.en"
    assert config.transcription.backend == "auto"
    assert config.transcription.language == "auto"
    assert config.summary.enabled is False
    assert config.keep_video is False
    assert load(override).rate_limit_seconds == 5


def test_config_init_preserves_existing_file(tmp_path):
    path = tmp_path / "example.yaml"
    assert cli.main(["config", "init", "--config", str(path)]) == 0
    first = path.read_text()
    assert first == Path("examples/config.example.yaml").read_text()
    assert cli.main(["--config", str(path), "config", "init"]) == 1
    assert path.read_text() == first


def test_frontmatter_and_collision(tmp_path):
    config = Config(output_dir=tmp_path, transcription=Transcription(model="tiny"))
    media = tmp_path / "media.m4a"
    media.touch()
    source = parse(URL)
    path = write_note(config, source, METADATA, TRANSCRIPT, "Example summary.", media)
    original = path.read_text()
    frontmatter = yaml.safe_load(original.split("---", 2)[1])
    assert datetime.fromisoformat(frontmatter.pop("filed")).utcoffset().total_seconds() == 0
    assert frontmatter == {
        "title": "Example: title",
        "source": URL,
        "platform": "instagram",
        "id": "Example",
        "author": "@example_creator",
        "author_url": "https://www.instagram.com/example_creator/",
        "posted": "2026-01-02",
        "language": "en",
        "duration_seconds": 11.5,
        "transcribed_with": "faster-whisper tiny",
        "context_hint": False,
        "corrections_applied": 0,
        "tags": ["reel2note", "instagram"],
    }
    assert path.relative_to(tmp_path).as_posix() == "instagram/@example_creator/2026-01-02 Example.md"
    assert f"# @example_creator — 2026-01-02\n\n<{URL}>" in original
    assert "## Caption\n\nAn example caption." in original
    assert "## Summary\n\nExample summary." in original
    assert "## Transcript\n\nAn example transcript." in original
    second = write_note(config, source, METADATA, TRANSCRIPT, None, media)
    assert second != path
    assert path.read_text() == original
    assert "## Summary" not in second.read_text()


@pytest.mark.parametrize(("value", "expected"), [
    ("../example\\name:?", "_example_name__"), ("..", "_"),
    ("CON", "_CON"), ("example\nname", "example_name"),
])
def test_safe_name(value, expected):
    assert safe_name(value) == expected


def test_duplicate_skips_network_even_without_state(settings, worker_stubs, capsys):
    assert cli.main(["add", URL]) == 0
    assert capsys.readouterr().out.startswith("FILED ")
    alias = "https://www.instagram.com/example_creator/reel/Example/?x=1"
    assert cli.main(["add", alias]) == 0
    assert "SKIPPED duplicate instagram:Example " in capsys.readouterr().out
    config = load(settings)
    config.state_path.unlink()
    assert cli.main(["add", alias]) == 0
    assert "SKIPPED duplicate instagram:Example " in capsys.readouterr().out
    assert cli.main(["status"]) == 0
    assert capsys.readouterr().out == "Seen 1\n"
    assert worker_stubs == [URL]
    assert not list(config.output_dir.rglob("*.m4a"))
    assert not list(config.output_dir.glob(".reel2note-*"))


def test_summary_failure_files_a_note(settings, worker_stubs, monkeypatch, capsys):
    settings.write_text(settings.read_text() + "summary:\n  enabled: true\n"
                        "  base_url: https://api.example.com/v1\n  model: example-model\n")

    def offline(*args, **kwargs):
        raise OSError("example connection failure")

    monkeypatch.setattr(summary.urllib.request, "urlopen", offline)
    assert cli.main(["add", URL]) == 0
    output = capsys.readouterr()
    assert output.err == "WARNING summary request failed\n"
    note = Path(output.out.removeprefix("FILED ").strip())
    assert "## Transcript" in note.read_text()
    assert "## Summary" not in note.read_text()


def test_summary_request(monkeypatch):
    from io import BytesIO

    def respond(request, *, timeout):
        assert request.full_url == "https://api.example.com/v1/chat/completions"
        assert request.get_method() == "POST"
        assert request.get_header("Authorization") == "Bearer example-key"
        assert json.loads(request.data)["messages"][-1]["content"] == TRANSCRIPT.text
        assert timeout == 20
        return BytesIO(b'{"choices":[{"message":{"content":"Example summary."}}]}')

    monkeypatch.setenv("EXAMPLE_API_KEY", "example-key")
    monkeypatch.setattr(summary.urllib.request, "urlopen", respond)
    config = Summary(True, "https://api.example.com/v1/", "example-model", "EXAMPLE_API_KEY")
    assert summary.summarize(TRANSCRIPT.text, config) == ("Example summary.", None)


def test_list_and_mixed_exit_code(tmp_path, settings, worker_stubs, capsys):
    links = tmp_path / "links.txt"
    links.write_text(f"\ufeff  # example list\n\ninvalid\n  {URL}  \n", encoding="utf-8")
    assert cli.list_urls(links) == ["invalid", URL]
    assert cli.main(["add", "--list", str(links)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("FAILED ")
    assert lines[1].startswith("FILED ")
    assert cli.main(["add"]) == 1


def test_downloader_always_disables_cookies(tmp_path, monkeypatch):
    def fake_run(command, **kwargs):
        assert command[:3] == [sys.executable, "-m", "yt_dlp"]
        assert "--ignore-config" in command
        assert [arg for arg in command if "cook" in arg] == ["--no-cookies"]
        assert command[command.index("--socket-timeout") + 1] == "30"
        assert command[command.index("--retries") + 1] == "2"
        assert command[-2:] == ["--", URL]
        (tmp_path / "media.m4a").touch()
        (tmp_path / "media.info.json").write_text(json.dumps(METADATA))

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert download(URL, tmp_path) == (tmp_path / "media.m4a", METADATA)


def test_worker_timeout(tmp_path):
    with pytest.raises(TimeoutError, match="link exceeded"):
        run_worker([sys.executable, "-c", "import time; time.sleep(30)"], 0.15, tmp_path)


def test_faster_whisper_receives_float32_audio_and_uses_vad(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import numpy as np

    samples = np.full(184000, 0.5, dtype="<f4")

    def fake_run(command, **kwargs):
        assert command[0] == "ffmpeg"
        assert command[command.index("-ar") + 1] == "16000"
        assert command[command.index("-ac") + 1] == "1"
        assert command[-3:] == ["-f", "f32le", "-"]
        return SimpleNamespace(stdout=samples.tobytes())

    def fake_model(model, **kwargs):
        assert model == "tiny"
        assert kwargs == {"device": "cpu", "compute_type": "int8"}

        def recognize(audio, **options):
            assert isinstance(audio, np.ndarray)
            assert audio.dtype == np.float32
            np.testing.assert_array_equal(audio, samples)
            assert options == {"language": None, "vad_filter": True}
            return [SimpleNamespace(text=TRANSCRIPT.text)], SimpleNamespace(language="en")

        return SimpleNamespace(transcribe=recognize)

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=fake_model))
    assert transcribe(tmp_path / "media.m4a", tmp_path, Transcription("faster-whisper", "tiny")) == TRANSCRIPT


def test_backend_failure_includes_backend_name(tmp_path, monkeypatch):
    from types import SimpleNamespace

    def broken_model(*args, **kwargs):
        raise ValueError("model unavailable")

    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: SimpleNamespace(stdout=b""))
    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=broken_model))
    with pytest.raises(RuntimeError, match="faster-whisper: model unavailable"):
        transcribe(tmp_path / "media.m4a", tmp_path, Transcription("faster-whisper", "tiny"))


@pytest.mark.parametrize("mlx_usable", [True, False])
def test_auto_selects_mlx_only_when_importable(tmp_path, monkeypatch, request, mlx_usable):
    import wave
    from types import SimpleNamespace

    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    monkeypatch.setattr(platform, "machine", lambda: "arm64")
    _mlx_available.cache_clear()
    request.addfinalizer(_mlx_available.cache_clear)

    def run(command, **kwargs):
        if command[-1] == "-":
            return SimpleNamespace(stdout=bytes(16000 * 4))
        with wave.open(command[-1], "wb") as audio:
            audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            audio.writeframes(bytes(16000 * 2))

    def recognize_mlx(wav, *, path_or_hf_repo, language):
        assert Path(wav) == tmp_path / "audio.wav"
        assert path_or_hf_repo == "mlx-community/whisper-tiny-mlx"
        assert language is None
        return {"text": "Example", "language": "en"}

    def recognize_faster(audio, **kwargs):
        return [SimpleNamespace(text="Example")], SimpleNamespace(language="en")

    mlx = SimpleNamespace(transcribe=recognize_mlx) if mlx_usable else None
    model = SimpleNamespace(transcribe=recognize_faster)
    monkeypatch.setitem(sys.modules, "mlx_whisper", mlx)
    monkeypatch.setattr(subprocess, "run", run)

    backend = "mlx-whisper" if mlx_usable else "faster-whisper"
    config = Transcription("auto", "tiny")
    assert available(config)["mlx-whisper"] is mlx_usable
    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=lambda *a, **kw: model))
    assert transcribe(tmp_path / "media.m4a", tmp_path, config) == (
        Transcript("Example", "en", 1, backend)
    )


def test_version_does_not_require_subcommand(capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"reel2note {cli.version('reel2note')}"


def test_batch_continues_after_timeout_and_waits_before_next_download(
    settings, worker_stubs, monkeypatch, capsys,
):
    settings.write_text(settings.read_text().replace("rate_limit_seconds: 0", "rate_limit_seconds: 5"))
    original_worker = pipeline.run_worker
    waits = []
    original_url = "https://www.youtube.com/watch?v=Example1234"

    def run(command, timeout, directory):
        if command[-2] == original_url:
            raise TimeoutError("link exceeded 900s timeout")
        return original_worker(command, timeout, directory)

    monkeypatch.setattr(pipeline, "run_worker", run)
    monkeypatch.setattr(pipeline.time, "monotonic", lambda: 100)
    monkeypatch.setattr(pipeline.time, "sleep", waits.append)
    assert cli.main(["add", original_url, URL]) == 1
    failed, filed = capsys.readouterr().out.splitlines()
    assert failed == "FAILED link exceeded 900s timeout"
    assert filed.startswith("FILED ")
    assert worker_stubs == [URL]
    assert waits == [5]


def test_keep_video_retains_media_beside_note(settings, worker_stubs, capsys):
    settings.write_text(settings.read_text() + "keep_video: true\n")
    assert cli.main(["add", URL]) == 0
    note = Path(capsys.readouterr().out.removeprefix("FILED ").strip())
    assert note.with_suffix(".media.m4a").read_bytes() == b"example"
