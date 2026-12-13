import json
import re
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from html.parser import HTMLParser

from .pipeline import Result, add_result
from .sources import parse


class RateLimited(Exception):
    def __init__(self):
        super().__init__("Instagram is rate-limiting logged-out requests; try later")


class AccountTimeout(BaseException):
    """Escape per-link exception handlers and cancel the current worker."""


@contextmanager
def deadline(seconds):
    def expired(*_):
        raise AccountTimeout()

    previous = signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def shortcode_date(code):
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    media_id = 0
    for char in code:
        media_id = media_id * 64 + alphabet.index(char)
    millis = (media_id >> 23) + 1314220021721
    return datetime.fromtimestamp(millis / 1000, timezone.utc).strftime("%Y%m%d")


class ProfilePage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.user = {}
        self.in_json = False

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.in_json = dict(attrs).get("type") == "application/json"

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_json = False

    def handle_data(self, data):
        if self.in_json:
            try:
                self.collect(json.loads(data))
            except json.JSONDecodeError:
                pass

    def collect(self, obj):
        if isinstance(obj, dict):
            user = obj.get("xig_user_by_username")
            if isinstance(user, dict):
                self.user.update(user)
            for child in obj.values():
                self.collect(child)
        elif isinstance(obj, list):
            for child in obj:
                self.collect(child)


def instagram(account, limit, delay):
    try:
        from instaloader import Instaloader
    except ImportError:
        raise RuntimeError("install reel2note[instagram] for experimental listing") from None
    profile = f"https://www.instagram.com/{account.handle}/"
    connection = "polaris_ordered_timeline_connection"
    with Instaloader(quiet=True, max_connection_attempts=1) as loader, \
            loader.context.get_anonymous_session() as session:
        session.trust_env = False

        def request(method, url, **kwargs):
            session.cookies.clear()
            response = session.request(method, url, allow_redirects=False, timeout=30, **kwargs)
            if response.status_code in {401, 429}:
                raise RateLimited()
            if response.status_code != 200:
                raise ValueError(f"Instagram public listing returned HTTP {response.status_code}")
            return response

        html = request("GET", profile, headers={"Accept": "text/html", "Sec-Fetch-Dest": "document",
                       "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Site": "none"}).text
        page = ProfilePage()
        page.feed(html)
        user = page.user
        if connection not in user:
            raise ValueError("public profile has no visible timeline")
        timeline = user[connection]
        visited = set()
        for page_index in range(4):
            for edge in timeline["edges"]:
                node = edge["node"]
                code = node.get("code") or node.get("shortcode") or ""
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,12}", code):
                    continue
                if node.get("media_type") != 2 and node.get("is_video") is not True:
                    continue
                caption = node.get("caption") or {}
                stamp = node.get("taken_at") or node.get("taken_at_timestamp")
                date = (datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y%m%d")
                        if stamp else shortcode_date(code))
                yield f"https://www.instagram.com/reel/{code}/", {
                    "description": caption.get("text", "") if isinstance(caption, dict) else caption,
                    "upload_date": date, "uploader": account.handle,
                }
                limit -= 1
                if not limit:
                    return
            info = timeline.get("page_info") or {}
            cursor = info.get("end_cursor")
            if page_index == 3 or not info.get("has_next_page") or not cursor or cursor in visited:
                return
            visited.add(cursor)
            time.sleep(delay)
            variables = {"id": user["id"], "after": cursor, "first": 12, "last": None,
                         "before": None, "__relay_internal__pv__PolarisSEOIsCrawlerrelayprovider": False}
            form = {"doc_id": "28904005159232689", "variables": json.dumps(variables)}
            headers = {"Referer": profile}
            lsd = re.search(r'"LSD",\[\],\{[^{}]*"token":"([^"]+)"', html)
            if lsd:
                form["lsd"] = headers["X-FB-LSD"] = lsd[1]
            response = request("POST", "https://www.instagram.com/api/graphql", data=form,
                               headers=headers)
            timeline = response.json()["data"]["node"][connection]


def listing(account, limit, delay):
    if account.platform == "instagram":
        yield from instagram(account, limit, delay)
        return
    youtube = account.platform == "youtube"
    base = (f"https://www.youtube.com/@{account.handle}/shorts" if youtube
            else f"https://www.tiktok.com/@{account.handle}")
    result = subprocess.run([sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-cookies",
                             "--no-cache-dir", "--flat-playlist", "--playlist-end", str(limit),
                             "--dump-single-json", "--", base], capture_output=True, text=True)
    if result.returncode:
        raise ValueError(f"{account.platform} public listing failed without cookies")
    for entry in json.loads(result.stdout)["entries"][:limit]:
        ident = (entry or {}).get("id") or ""
        if re.fullmatch(r"[A-Za-z0-9_-]+" if youtube else r"\d+", ident):
            url = f"https://www.youtube.com/shorts/{ident}" if youtube else f"{base}/video/{ident}"
            yield url, {}


def watch(batch, args, emit):
    failed = False
    cooldown = False
    previewed = set()
    first = True
    for account in batch.config.watch:
        if args.only and account.handle != args.only.removeprefix("@"):
            continue
        label = f"{account.platform}/@{account.handle}"
        if account.platform == "instagram":
            print(f"EXPERIMENTAL {label}", file=sys.stderr)
        try:
            if account.platform == "instagram" and cooldown:
                raise RateLimited()
            if not first:
                time.sleep(batch.config.rate_limit_seconds)
            first = False
            with deadline(batch.config.account_timeout_seconds):
                count = 0
                visited = set()
                for url, metadata in listing(account, args.limit, batch.config.rate_limit_seconds):
                    key = parse(url).key
                    if key in visited:
                        continue
                    visited.add(key)
                    if key in previewed:
                        result = Result("SKIPPED", key)
                    else:
                        result = add_result(batch, url, preview=args.dry_run, options={
                            "metadata": metadata, "tags": account.tags, "folder": account.folder})
                    if result.status == "WOULD_FILE":
                        previewed.add(key)
                    if result.status == "FAILED":
                        failed = True
                    emit(result)
                    if result.status in {"FILED", "WOULD_FILE"}:
                        count += 1
                        if count >= args.max_new:
                            break
        except (Exception, AccountTimeout) as error:
            if isinstance(error, RateLimited):
                cooldown = True
            message = "account timeout exceeded" if isinstance(error, AccountTimeout) else str(error)
            print(f"FAILED {label} {message}", file=sys.stderr)
            failed = True
    return int(failed)
