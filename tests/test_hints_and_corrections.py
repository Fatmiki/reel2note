import json
import subprocess
import sys
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from reel2note import cli, pipeline
from reel2note.config import Transcription, load
from reel2note.corrections import apply_corrections, load_corrections
from reel2note.transcribe import Transcript, build_hint, transcribe


def test_hint_metadata_order_and_cleanup():
    config = Transcription(base_hint=" #AI\n tools https://example.com/#skip ")
    metadata = {"uploader": "Example Studio", "description": " #ClaudeCode\twww.example.org Then #Ollama"}
    assert build_hint(config, metadata) == "AI tools Example Studio ClaudeCode Then Ollama. Hello, and welcome back."
    assert build_hint(Transcription(), {"channel": "Studio", "caption": "#Tools"}) == "Studio Tools. Hello, and welcome back."
    assert build_hint(Transcription(context_hint=False, base_hint="Tools"), metadata) == ""
    assert build_hint(Transcription(style_hint=""), {"caption": "lower case caption"}) == "lower case caption"


def test_style_hint_survives_truncation():
    hint = build_hint(Transcription(), {"caption": "word " * 200})
    assert len(hint) <= 600
    assert hint.endswith(". Hello, and welcome back.")


@pytest.mark.parametrize(("caption", "expected"), [
    ("word " * 119 + "unfinished", ("word " * 115).rstrip() + ". Hello, and welcome back."),
    ("word " * 119 + "exact extra", ("word " * 115).rstrip() + ". Hello, and welcome back."),
    ("x" * 601, ""),
])
def test_hint_truncates_at_word_boundary(caption, expected):
    assert build_hint(Transcription(), {"caption": caption}) == expected


@pytest.mark.parametrize(("backend", "hint", "supported", "fails"), [
    ("faster-whisper", "AI tools", True, False),
    ("faster-whisper", "AI tools", True, True),
    ("mlx-whisper", "AI tools", True, False),
    ("whisper-cpp", "AI tools", True, False),
    ("whisper-cpp", "AI tools", True, True),
    ("whisper-cpp", "AI tools", False, False),
    ("whisper-cpp", "", True, False),
])
def test_backend_prompt_and_retry(tmp_path, monkeypatch, backend, hint, supported, fails):
    prompts = []
    probes = []

    def recognize(prompt):
        prompts.append(prompt)
        if fails and prompt:
            raise ValueError("prompt failed")

    def run(command, **kwargs):
        if command[-1] == "--help":
            probes.append(command)
            flag = "--prompt PROMPT" if supported else "--prompt-cache FILE"
            return SimpleNamespace(stdout="", stderr=f"  {flag}\n")
        if command[0] == "ffmpeg":
            if command[-1] == "-":
                return SimpleNamespace(stdout=bytes(16000 * 4))
            with wave.open(command[-1], "wb") as audio:
                audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
                audio.writeframes(bytes(16000 * 2))
            return None

        recognize(command[command.index("--prompt") + 1] if "--prompt" in command else None)
        Path(command[command.index("-of") + 1]).with_suffix(".json").write_text(
            json.dumps({"transcription": [{"text": "Example"}], "result": {"language": "en"}})
        )

    def faster(audio, **kwargs):
        def segments():
            recognize(kwargs.get("initial_prompt"))
            yield SimpleNamespace(text="Example")
        return segments(), SimpleNamespace(language="en")

    def mlx(audio, **kwargs):
        recognize(kwargs.get("initial_prompt"))
        return {"text": "Example", "language": "en"}

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(
        WhisperModel=lambda *args, **kwargs: SimpleNamespace(transcribe=faster)
    ))
    monkeypatch.setitem(sys.modules, "mlx_whisper", SimpleNamespace(transcribe=mlx))
    result = transcribe(tmp_path / "media.m4a", tmp_path, Transcription(backend), hint)
    assert result == Transcript("Example", "en", 1, backend, bool(hint and supported and not fails))
    assert prompts == ([hint, None] if fails else [hint if hint and supported else None])
    assert probes == ([["whisper-cli", "--help"]] if backend == "whisper-cpp" and hint else [])


def test_corrections_missing(tmp_path):
    assert load_corrections(tmp_path / "missing.yaml") == {}


@pytest.mark.parametrize(("contents", "message"), [
    ("[", "invalid YAML"),
    ("[word]", "YAML mapping"),
    ("word: 42", "string values"),
    ("42: word", "string keys"),
])
def test_corrections_invalid(tmp_path, contents, message):
    path = tmp_path / "corrections.yaml"
    path.write_text(contents)
    with pytest.raises(ValueError, match=message) as error:
        load_corrections(path)
    assert len(str(error.value).splitlines()) == 1


def test_corrections_match_whole_phrases_once():
    rules = {
        "cloud": "Cloud",
        "cloud code": "Claude Code",
        "Claude Code": "No cascade",
        "11 labs": "ElevenLabs",
        "tool.+": r"Tool\1",
    }
    original = "CLOUD Code, cloudy cloud_ cloud2 2cloud cloudé cloud! 11  LABS and 11\nlabs; tool.+ toolaa."
    corrected = r"Claude Code, cloudy cloud_ cloud2 2cloud cloudé Cloud! ElevenLabs and ElevenLabs; Tool\1 toolaa."
    assert apply_corrections(original, rules) == (corrected, 5)


def test_longer_correction_wins_even_when_it_starts_later():
    rules = {"early phrase": "First", "phrase with more words": "Longest", "early": "Start"}
    assert apply_corrections("early phrase with more words", rules) == ("Start Longest", 2)


@pytest.mark.parametrize("custom_path", [False, True])
def test_corrections_init_preserves_existing(tmp_path, custom_path):
    config_file = tmp_path / "config.yaml"
    config_file.write_text("corrections_path: editable/rules.yaml\n" if custom_path else "{}")
    path = tmp_path / ("editable/rules.yaml" if custom_path else "corrections.yaml")
    assert load(config_file).corrections_path == path
    args = ["corrections", "init", "--config", str(config_file)]
    assert cli.main(args) == 0
    assert path.read_text() == Path("examples/corrections.example.yaml").read_text()
    assert load_corrections(path)["cloud code"] == "Claude Code"
    path.write_text("Olama: Ollama\n")
    assert cli.main(args) == 1
    assert path.read_text() == "Olama: Ollama\n"


def test_worker_corrects_before_summary_and_preserves_caption(tmp_path, monkeypatch):
    config_file = tmp_path / "config.yaml"
    config_file.write_text(yaml.safe_dump({"output_dir": str(tmp_path / "notes")}))
    (tmp_path / "corrections.yaml").write_text("cloud code: Claude Code\n")
    media = tmp_path / "media.m4a"
    media.touch()
    metadata = {"uploader": "Example Studio", "description": "cloud code #caption"}
    monkeypatch.setattr(pipeline, "download", lambda *_: (media, metadata))

    def recognize(media, directory, config, hint):
        assert hint == "Example Studio cloud code caption. Hello, and welcome back."
        return Transcript("cloud code twice: CLOUD CODE", "en", 1, "test", True)

    def summarize(text, config):
        assert text == "Claude Code twice: Claude Code"
        return "Example summary", None

    monkeypatch.setattr(pipeline, "transcribe", recognize)
    monkeypatch.setattr(pipeline, "summarize", summarize)
    pipeline.worker(config_file, None, None, "https://www.instagram.com/reel/Example/", tmp_path)
    result = json.loads((tmp_path / "result.json").read_text())
    note = Path(result["path"]).read_text()
    fields = yaml.safe_load(note.split("---", 2)[1])
    assert fields["context_hint"] is True
    assert fields["corrections_applied"] == 2
    assert "## Caption\n\ncloud code #caption" in note
    assert "## Transcript\n\nClaude Code twice: Claude Code" in note
