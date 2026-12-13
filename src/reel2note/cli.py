import argparse
import json
from dataclasses import asdict
import os
import shutil
import subprocess
import sys
import tempfile
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from . import state
from .config import EXAMPLE, config_path, load
from .corrections import EXAMPLE as CORRECTIONS_EXAMPLE
from .pipeline import Batch, add_result
from .server import serve
from .watch import watch
from .transcribe import available


def list_urls(path):
    return [
        line for raw in Path(path).read_text(encoding="utf-8-sig").splitlines()
        if (line := raw.strip()) and not line.startswith("#")
    ]


def doctor(config, path):
    print(f"Python {sys.version.split()[0]}")
    try:
        print(f"yt-dlp {version('yt-dlp')}")
        downloader = True
    except PackageNotFoundError:
        print("yt-dlp missing")
        downloader = False

    ffmpeg = shutil.which("ffmpeg")
    try:
        result = subprocess.run([ffmpeg, "-version"], check=True, timeout=5,
                                capture_output=True, text=True) if ffmpeg else None
    except (OSError, subprocess.SubprocessError):
        result = None
    print(result.stdout.splitlines()[0] if result and result.stdout else "ffmpeg unavailable")

    backends = available(config.transcription)
    for backend, present in backends.items():
        print(f"{backend} {'available' if present else 'unavailable'}")
    print(f"Config {path} ({'found' if path.is_file() else 'defaults'})")

    output = config.output_dir
    try:
        parent = next(p for p in (output, *output.parents) if p.exists())
        with tempfile.TemporaryFile(dir=parent):
            writable = os.access(parent, os.W_OK | os.X_OK)
    except OSError:
        writable = False
    print(f"Output {output} {'writable' if writable else 'not writable'}")
    backend = config.transcription.backend
    usable = (backends["faster-whisper"] or backends["mlx-whisper"]
              if backend == "auto" else backends[backend])
    return 0 if downloader and result and usable and writable else 1


def options(parser):
    parser.add_argument("--config", default=argparse.SUPPRESS)
    parser.add_argument("--output", default=argparse.SUPPRESS)
    parser.add_argument("--model", default=argparse.SUPPRESS)


def failure(error):
    reason = " ".join(str(error).splitlines()).strip() or type(error).__name__
    print(f"FAILED {reason}")


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def main(argv=None):
    parser = argparse.ArgumentParser(prog="reel2note")
    parser.add_argument("--version", action="version", version=f"%(prog)s {version('reel2note')}")
    options(parser)
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add", help="file notes from video URLs")
    add.add_argument("urls", nargs="*")
    add.add_argument("--list", metavar="FILE")
    add.add_argument("--json", action="store_true")
    options(add)
    watcher = commands.add_parser("watch", help="file recent videos (Instagram is EXPERIMENTAL)")
    options(watcher)
    watcher.add_argument("--json", action="store_true")
    watcher.add_argument("--dry-run", action="store_true")
    watcher.add_argument("--only", metavar="HANDLE")
    watcher.add_argument("--limit", type=positive, default=20)
    watcher.add_argument("--max-new", type=positive, default=3)
    options(commands.add_parser("mcp", help="start the local stdio server"))
    options(commands.add_parser("doctor", help="check local dependencies"))
    options(commands.add_parser("status", help="count seen links"))
    setup = commands.add_parser("config", help="manage configuration")
    options(setup)
    options(setup.add_subparsers(dest="action", required=True).add_parser("init"))
    corrections = commands.add_parser("corrections", help="manage transcript corrections")
    options(corrections)
    options(corrections.add_subparsers(dest="action", required=True).add_parser("init"))
    args = parser.parse_args(argv)
    explicit = getattr(args, "config", None)
    path = config_path(explicit).resolve()
    output = getattr(args, "output", None)
    model = getattr(args, "model", None)

    try:
        if args.command == "config":
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8") as file:
                file.write(EXAMPLE)
            print(f"Created {path}")
            return 0
        config = load(path, output, model,
                      required=bool(explicit or os.environ.get("REEL2NOTE_CONFIG")))
        if args.command == "corrections":
            destination = config.corrections_path
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("x", encoding="utf-8") as file:
                file.write(CORRECTIONS_EXAMPLE)
            print(f"Created {destination}")
            return 0
        if args.command == "doctor":
            return doctor(config, path)
        if args.command == "status":
            with state.locked(config.state_path):
                seen = state.read(config.state_path)
            print(f"Seen {len(seen)}")
            return 0
        if args.command == "mcp":
            serve(config, path, model)
            return 0
        batch = Batch(config, path, output, model)

        def emit(result):
            print(json.dumps(asdict(result)) if args.json else result, flush=True)

        if args.command == "watch":
            return watch(batch, args, emit)
        urls = args.urls + (list_urls(args.list) if args.list else [])
        if not urls:
            raise ValueError("provide at least one URL or a nonempty --list")
    except Exception as error:
        if getattr(args, "json", False) or args.command == "mcp":
            print(f"FAILED {error}", file=sys.stderr)
        else:
            failure(error)
        return 1

    status = 0
    for url in urls:
        result = add_result(batch, url)
        emit(result)
        if result.status == "FAILED":
            status = 1
    return status
