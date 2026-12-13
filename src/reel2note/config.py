import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class Transcription:
    backend: str = "auto"
    model: str = "small"
    language: str = "auto"
    whisper_cli: str = "whisper-cli"
    context_hint: bool = True
    base_hint: str = ""
    style_hint: str = "Hello, and welcome back."


@dataclass
class Summary:
    enabled: bool = False
    base_url: str = ""
    model: str = ""
    api_key_env: str = "OPENAI_API_KEY"


@dataclass
class Cleanup:
    enabled: bool = False
    max_tokens: int = 1500
    timeout_seconds: float = 60
    base_url: str | None = None
    model: str | None = None
    api_key_env: str | None = None


@dataclass
class Account:
    platform: str
    handle: str
    folder: str | None = None
    tags: list[str] = field(default_factory=list)

    def __post_init__(self):
        self.handle = self.handle.removeprefix("@")
        if self.platform not in {"instagram", "youtube", "tiktok"}:
            raise ValueError("invalid watch platform")
        if not re.fullmatch(r"[\w.-]+", self.handle) or self.handle in {".", ".."}:
            raise ValueError("invalid watch handle")
        if self.folder is not None and (not isinstance(self.folder, str)
                or Path(self.folder).is_absolute() or ".." in Path(self.folder).parts):
            raise ValueError("watch folder must be relative to output_dir")
        if not isinstance(self.tags, list) or not all(isinstance(t, str) for t in self.tags):
            raise ValueError("watch tags must be a list of strings")


@dataclass
class Config:
    output_dir: Path = Path("notes")
    folder_template: str = "{platform}/{author}"
    filename_template: str = "{date} {id}.md"
    transcription: Transcription = field(default_factory=Transcription)
    summary: Summary = field(default_factory=Summary)
    state_path: Path = Path("~/.local/state/reel2note/seen.json")
    rate_limit_seconds: float = 5
    video_timeout_seconds: float = 900
    keep_video: bool = False
    watch: list[Account] = field(default_factory=list)
    account_timeout_seconds: float = 1800
    corrections_path: Path = Path("corrections.yaml")
    cleanup: Cleanup = field(default_factory=Cleanup)


EXAMPLE = """\
output_dir: ~/Notes/Reels
folder_template: "{platform}/{author}"
filename_template: "{date} {id}.md"
transcription:
  backend: auto
  model: small
  language: auto
  whisper_cli: whisper-cli
  context_hint: true
  base_hint: ""
  style_hint: "Hello, and welcome back."
corrections_path: corrections.yaml
summary:
  enabled: false
  base_url: https://api.example.com/v1
  model: example-model
  api_key_env: OPENAI_API_KEY
cleanup:
  enabled: false
  max_tokens: 1500
  timeout_seconds: 60
state_path: ~/.local/state/reel2note/seen.json
rate_limit_seconds: 5
video_timeout_seconds: 900
keep_video: false
account_timeout_seconds: 1800
watch: []
# Example entry (Instagram listing is EXPERIMENTAL)
# watch:
#   - platform: instagram
#     handle: example_creator
#     folder: examples
#     tags: [example]
"""


def config_path(explicit=None):
    return Path(explicit or os.environ.get("REEL2NOTE_CONFIG")
                or "~/.config/reel2note/config.yaml").expanduser()


def load(path, output=None, model=None, *, required=False):
    if path.exists() or required:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if raw is None:
            raw = {}
        if not isinstance(raw, dict):
            raise ValueError("config must be a YAML mapping")
    else:
        raw = {}
    transcription = Transcription(**raw.pop("transcription", {}))
    summary = Summary(**raw.pop("summary", {}))
    cleanup = Cleanup(**raw.pop("cleanup", {}))
    config = Config(transcription=transcription, summary=summary, cleanup=cleanup, **raw)
    if not isinstance(config.watch, list):
        raise ValueError("watch must be a list")
    config.watch = [Account(**entry) for entry in config.watch]
    config.output_dir = Path(output or config.output_dir).expanduser().resolve()
    config.state_path = Path(config.state_path).expanduser().resolve()
    config.corrections_path = path.parent / Path(config.corrections_path).expanduser()
    if model:
        config.transcription.model = model
    if config.transcription.backend not in {"auto", "faster-whisper", "mlx-whisper", "whisper-cpp"}:
        raise ValueError("unknown transcription backend")
    if not isinstance(transcription.context_hint, bool) or not isinstance(transcription.base_hint, str) or not isinstance(transcription.style_hint, str):
        raise ValueError("transcription.context_hint must be a boolean, and base_hint and style_hint must be strings")
    for name in ("rate_limit_seconds", "video_timeout_seconds", "account_timeout_seconds"):
        value = getattr(config, name)
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) or value < 0
                or (name != "rate_limit_seconds" and value == 0)):
            raise ValueError(f"invalid {name}")
    if not isinstance(config.keep_video, bool) or not isinstance(config.summary.enabled, bool):
        raise ValueError("keep_video and summary.enabled must be booleans")
    if not isinstance(cleanup.enabled, bool):
        raise ValueError("cleanup.enabled must be a boolean")
    if type(cleanup.max_tokens) is not int or cleanup.max_tokens <= 0:
        raise ValueError("cleanup.max_tokens must be a positive integer")
    timeout = cleanup.timeout_seconds
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("cleanup.timeout_seconds must be a positive number")
    for name in ("base_url", "model", "api_key_env"):
        value = getattr(cleanup, name)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"cleanup.{name} must be a string")
    return config
