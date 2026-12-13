import json
import subprocess
import sys
import tempfile
import time
from contextlib import nullcontext
from dataclasses import dataclass, replace
from pathlib import Path

from . import state
from .cleanup import clean_transcript
from .config import load
from .corrections import apply_corrections, load_corrections
from .download import download
from .note import write_note
from .safety import run_worker
from .sources import parse
from .summary import summarize
from .transcribe import build_hint, transcribe


@dataclass
class Result:
    status: str
    key: str | None = None
    path: str | None = None
    error: str | None = None

    def __str__(self):
        if self.status == "SKIPPED":
            return f"SKIPPED duplicate {self.key} {self.path or ''}".rstrip()
        return f"{self.status} {self.error or self.path or self.key}"


def add_result(batch, url, **kwargs):
    key = None
    try:
        key = parse(url).key
        return batch.add(url, **kwargs)
    except Exception as error:
        return Result("FAILED", key, error=" ".join(str(error).splitlines()) or type(error).__name__)


class Batch:
    def __init__(self, config, config_file, output=None, model=None):
        self.config = config
        self.last_download = None
        self.command = [sys.executable, "-m", "reel2note.pipeline", str(config_file),
                        output or "", model or ""]

    def add(self, url, *, preview=False, options=None):
        source = parse(url)
        config = self.config
        # Atomic state replacement allows a read-only preview without creating a lock file.
        with nullcontext() if preview else state.locked(config.state_path):
            seen = state.read(config.state_path)
            if source.key in seen:
                existing = seen[source.key]
                return Result("SKIPPED", source.key, existing or None)
            existing = state.existing_note(config.output_dir, source)
            if existing:
                seen[source.key] = str(existing)
                if not preview:
                    state.save(config.state_path, seen)
                return Result("SKIPPED", source.key, str(existing))
            if preview:
                return Result("WOULD_FILE", source.key)

            config.output_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".reel2note-", dir=config.output_dir) as temp:
                directory = Path(temp)
                if self.last_download is not None:
                    elapsed = time.monotonic() - self.last_download
                    time.sleep(max(0, config.rate_limit_seconds - elapsed))
                try:
                    command = self.command + [source.canonical_url, temp]
                    if options:
                        (directory / "options.json").write_text(json.dumps(options))
                    run_worker(command, config.video_timeout_seconds, directory)
                finally:
                    self.last_download = time.monotonic()
                result = json.loads((directory / "result.json").read_text(encoding="utf-8"))
            if result["warning"]:
                for warning in result["warning"].splitlines():
                    print(f"WARNING {warning}", file=sys.stderr)
            seen[source.key] = result["path"]
            state.save(config.state_path, seen)
            return Result("FILED", source.key, result["path"])


def worker(config_file, output, model, url, temp):
    config = load(Path(config_file), output, model)
    corrections = load_corrections(config.corrections_path)
    source = parse(url)
    directory = Path(temp)
    media, metadata = download(source.canonical_url, directory)
    options_path = directory / "options.json"
    options = json.loads(options_path.read_text()) if options_path.exists() else {}
    if options.get("folder") is not None:
        config.folder_template = options["folder"]
    for key, value in options.get("metadata", {}).items():
        if not metadata.get(key):
            metadata[key] = value
    hint = build_hint(config.transcription, metadata)
    transcript = transcribe(media, directory, config.transcription, hint)
    corrected_text, count = apply_corrections(transcript.text, corrections)
    transcript = replace(transcript, text=corrected_text, corrections_applied=count)
    cleanup = clean_transcript(corrected_text, metadata, config.cleanup, config.summary)
    if cleanup and cleanup.text is not None:
        transcript = replace(transcript, text=cleanup.text)
    summary, warning = summarize(transcript.text, config.summary)
    if cleanup and cleanup.warning:
        warning = "\n".join(filter(None, (cleanup.warning, warning)))
    path = write_note(config, source, metadata, transcript, summary, media,
                      options.get("tags", []), cleanup=cleanup, raw_transcript=corrected_text)
    (directory / "result.json").write_text(
        json.dumps({"path": str(path), "warning": warning}), encoding="utf-8"
    )


if __name__ == "__main__":
    try:
        worker(*sys.argv[1:])
    except subprocess.CalledProcessError as error:
        lines = (error.stderr or "").strip().splitlines()
        print(lines[-1] if lines else f"external command exited with status {error.returncode}",
              file=sys.stderr)
        sys.exit(1)
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
