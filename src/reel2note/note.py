import os
import re
import tempfile
from datetime import datetime, timezone

import yaml


def safe_name(value):
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", str(value)).strip(" .")
    if safe.split(".", 1)[0].upper() in {
        "CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }:
        safe = "_" + safe
    return safe or "_"


def limit_name(value):
    return value.encode("utf-8")[:200].decode("utf-8", errors="ignore")


def write_note(config, source, metadata, transcript, summary, media, tags=(), *,
               cleanup=None, raw_transcript=None):
    filed = datetime.now(timezone.utc)
    raw_date = metadata.get("upload_date")
    try:
        posted = datetime.strptime(raw_date, "%Y%m%d").date() if raw_date else None
    except ValueError:
        posted = None
    display_date = (posted or filed.date()).isoformat()
    author = metadata.get("uploader") or metadata.get("channel") or "unknown"
    fields = {
        "title": metadata.get("title") or source.id,
        "source": source.canonical_url,
        "platform": source.platform,
        "id": source.id,
        "author": author,
        "posted": posted.isoformat() if posted else None,
        "language": transcript.language,
        "duration_seconds": transcript.duration if transcript.duration is not None else metadata.get("duration"),
        "transcribed_with": f"{transcript.backend} {config.transcription.model}",
        "context_hint": transcript.context_hint,
        "corrections_applied": transcript.corrections_applied,
        "filed": filed.isoformat(),
        "tags": list(dict.fromkeys(["reel2note", source.platform, *tags])),
    }
    author_url = metadata.get("uploader_url") or metadata.get("channel_url")
    if author_url:
        fields["author_url"] = author_url
    if cleanup is not None:
        fields.update(cleanup_status=cleanup.status, cleanup_model=cleanup.model,
                      cleanup_seconds=round(cleanup.seconds, 3))
    heading_author = " ".join(author.splitlines())
    sections = [
        f"---\n{yaml.safe_dump(fields, sort_keys=False, allow_unicode=True)}---",
        f"# {heading_author} — {display_date}",
        f"<{source.canonical_url}>",
        f"## Caption\n\n{metadata.get('description') or metadata.get('caption') or ''}",
    ]
    if summary:
        sections.append(f"## Summary\n\n{summary}")
    sections.append(f"## Transcript\n\n{transcript.text}")
    if cleanup is not None:
        sections.append(
            "## Raw transcript\n\n<details><summary>Raw transcript</summary>"
            f"\n\n{raw_transcript}\n\n</details>"
        )
    contents = "\n\n".join(sections) + "\n"

    values = {key: safe_name(fields[key]) for key in ("platform", "author", "id", "title")}
    values["date"] = display_date
    folder = config.output_dir.joinpath(*(
        limit_name(safe_name(part.format_map(values))) for part in config.folder_template.split("/") if part
    ))
    if not folder.resolve().is_relative_to(config.output_dir):
        raise ValueError("note folder escapes output directory")
    folder.mkdir(parents=True, exist_ok=True)
    filename = safe_name(config.filename_template.format_map(values))
    stem = filename[:-3] if filename.lower().endswith(".md") else filename
    stem = limit_name(stem) or "_"
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=media.parent) as staged:
        staged.write(contents)
        staged.flush()
        return publish_note(staged.name, folder, stem, media, config.keep_video)


def publish_note(staged, folder, stem, media, keep_video):
    for index in range(10000):
        suffix = f" ({index + 1})" if index else ""
        path = folder / f"{stem}{suffix}.md"
        retained = folder / f"{stem}{suffix}.media{media.suffix}"
        if keep_video:
            try:
                os.link(media, retained)
            except FileExistsError:
                continue
        try:
            os.link(staged, path)
            return path
        except FileExistsError:
            if keep_video:
                retained.unlink()
        except OSError:
            if keep_video:
                retained.unlink()
            raise
    raise ValueError("too many notes with the same filename")
