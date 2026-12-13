import importlib
import importlib.util
import json
import platform
import re
import shutil
import subprocess
import wave
from dataclasses import dataclass
from functools import lru_cache


@dataclass
class Transcript:
    text: str
    language: str | None
    duration: float | None
    backend: str
    context_hint: bool = False
    corrections_applied: int = 0


def build_hint(config, metadata):
    if not config.context_hint:
        return ""
    parts = (
        config.base_hint,
        metadata.get("uploader") or metadata.get("channel") or metadata.get("author"),
        metadata.get("description") or metadata.get("caption"),
    )
    hint = " ".join(str(part) for part in parts if part)
    hint = re.sub(r"(?i)(?:\b[a-z][a-z0-9+.-]*://|\bwww\.)\S+", " ", hint)
    hint = " ".join(hint.replace("#", "").split())
    # A lowercase caption makes Whisper drop capitals and punctuation, so end the hint
    # with a normally written sentence that sets the output style.
    style = config.style_hint.strip()
    suffix = ". " + style if hint and style else ""
    limit = 600 - len(suffix)
    if len(hint) > limit and hint[limit] != " ":
        hint = hint[:limit + 1].rpartition(" ")[0]
    hint = hint[:limit].rstrip()
    if not hint:
        return ""
    return hint.rstrip(" .,;:!?") + suffix if suffix else hint


# Retrying a failed MLX native import can abort the process.
@lru_cache(maxsize=1)
def _mlx_available():
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        return False
    try:
        importlib.import_module("mlx_whisper")
    except (ImportError, OSError, RuntimeError):
        return False
    return True


def available(config):
    return {
        "mlx-whisper": _mlx_available(),
        "faster-whisper": importlib.util.find_spec("faster_whisper") is not None,
        "whisper-cpp": shutil.which(config.whisper_cli) is not None,
    }


def _cpp_supports_prompt(binary):
    try:
        help_text = subprocess.run([binary, "--help"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(re.search(r"(?<!\S)--prompt(?=\s|[=,]|$)", help_text.stdout + "\n" + help_text.stderr))


def transcribe(media, directory, config, hint=""):
    backend = config.backend
    if backend == "auto":
        backend = "mlx-whisper" if _mlx_available() else "faster-whisper"
    if hint and backend == "whisper-cpp" and not _cpp_supports_prompt(config.whisper_cli):
        hint = ""
    try:
        if hint:
            try:
                transcript = _transcribe(media, directory, config, backend, hint)
            except Exception:
                pass
            else:
                transcript.context_hint = True
                return transcript
        return _transcribe(media, directory, config, backend, "")
    except subprocess.CalledProcessError as error:
        stderr = error.stderr or ""
        if isinstance(stderr, bytes):
            stderr = stderr.decode(errors="replace")
        lines = stderr.strip().splitlines()
        reason = lines[-1] if lines else str(error)
        raise RuntimeError(f"{backend}: {reason}") from error
    except Exception as error:
        reason = str(error) or type(error).__name__
        raise RuntimeError(f"{backend}: {reason}") from error


def _transcribe(media, directory, config, backend, hint):
    sample_rate = 16000
    decode = ["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-i", str(media),
              "-vn", "-ar", str(sample_rate), "-ac", "1"]
    language = None if config.language == "auto" else config.language
    prompt = {"initial_prompt": hint} if hint else {}
    if backend == "faster-whisper":
        import numpy as np
        from faster_whisper import WhisperModel

        pcm = subprocess.run(decode + ["-f", "f32le", "-"], check=True, capture_output=True)
        audio = np.frombuffer(pcm.stdout, dtype="<f4")
        model = WhisperModel(config.model, device="cpu", compute_type="int8")
        segments, info = model.transcribe(audio, language=language, vad_filter=True, **prompt)
        return Transcript(" ".join(s.text.strip() for s in segments), info.language,
                          audio.size / sample_rate, backend)

    wav = directory / "audio.wav"
    subprocess.run(decode + ["-c:a", "pcm_s16le", str(wav)],
                   check=True, capture_output=True, text=True)
    with wave.open(str(wav)) as audio:
        duration = audio.getnframes() / audio.getframerate()
    if backend == "mlx-whisper":
        import mlx_whisper

        model = config.model if "/" in config.model else f"mlx-community/whisper-{config.model}-mlx"
        result = mlx_whisper.transcribe(str(wav), path_or_hf_repo=model, language=language, **prompt)
        return Transcript(result["text"].strip(), result.get("language"), duration, backend)
    output = directory / "whisper"
    subprocess.run(
        [config.whisper_cli, "-m", config.model, "-f", str(wav),
         "-l", language or "auto", "-oj", "-of", str(output)] + (["--prompt", hint] if hint else []),
        check=True, capture_output=True, text=True,
    )
    result = json.loads(output.with_suffix(".json").read_text(encoding="utf-8"))
    return Transcript(" ".join(s["text"].strip() for s in result["transcription"]),
                      result.get("result", {}).get("language"), duration, backend)
