import json
import subprocess
import sys


def download(url, directory):
    subprocess.run(
        [
            sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-cookies", "--no-cache-dir",
            "--socket-timeout", "30", "--retries", "2", "--no-playlist",
            "--quiet", "--no-progress", "--write-info-json", "-f", "bestaudio/best",
            "-o", str(directory / "media.%(ext)s"), "--", url,
        ],
        check=True, capture_output=True, text=True,
    )
    metadata = directory / "media.info.json"
    media = [path for path in directory.glob("media.*") if path != metadata and path.is_file()]
    if len(media) != 1 or not metadata.is_file():
        raise ValueError("download did not produce one media file and its metadata")
    return media[0], json.loads(metadata.read_text(encoding="utf-8"))
