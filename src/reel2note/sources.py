import hashlib
import re
from typing import NamedTuple
from urllib.parse import parse_qs, urlsplit, urlunsplit


class Source(NamedTuple):
    platform: str
    id: str
    canonical_url: str

    @property
    def key(self):
        return f"{self.platform}:{self.id}"


def instagram(host, path, query):
    if host not in {"instagram.com", "m.instagram.com"}:
        return None
    match = re.fullmatch(r"(?:[^/]+/)?(reels?|p)/([\w-]+)", path)
    if match:
        kind, code = match.groups()
        kind = "p" if kind == "p" else "reel"
        return Source("instagram", code, f"https://www.instagram.com/{kind}/{code}/")


def youtube(host, path, query):
    if host == "youtu.be":
        video_id = path
        kind = "watch"
    elif host in {"youtube.com", "m.youtube.com", "music.youtube.com"}:
        if path.startswith("shorts/"):
            kind, video_id = path.split("/", 1)
        elif path == "watch":
            kind, video_id = "watch", parse_qs(query).get("v", [""])[0]
        else:
            return None
    else:
        return None
    if re.fullmatch(r"[A-Za-z0-9_-]+", video_id):
        suffix = f"shorts/{video_id}" if kind == "shorts" else f"watch?v={video_id}"
        return Source("youtube", video_id, f"https://www.youtube.com/{suffix}")


def tiktok(host, path, query):
    if host in {"tiktok.com", "m.tiktok.com"}:
        match = re.fullmatch(r"(@[\w.-]+)/video/(\d+)", path)
        if match:
            user, video_id = match.groups()
            return Source("tiktok", video_id, f"https://www.tiktok.com/{user}/video/{video_id}")
    if host == "vm.tiktok.com" and re.fullmatch(r"[\w-]+", path):
        return Source("tiktok", path, f"https://vm.tiktok.com/{path}/")


PARSERS = (instagram, youtube, tiktok)


def parse(url):
    parts = urlsplit(url.strip())
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None:
        raise ValueError("expected an HTTP or HTTPS URL without credentials")
    host = parts.hostname.lower().removeprefix("www.")
    for parser in PARSERS:
        source = parser(host, parts.path.strip("/"), parts.query)
        if source:
            return source
    canonical = urlunsplit(parts._replace(fragment=""))
    return Source("other", hashlib.sha256(canonical.encode()).hexdigest()[:20], canonical)
