"""Exact replay destinations. No network access or player-name matching while browsing."""

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlencode, urlsplit

from .planning.benchmarks import fingerprint
from .planning.profiles import PROFILES
from .planning.reference import GAME5_HASH, is_game5
from .tournament_vods import ALTERNATE_VIDEOS, SC2LINKS, YOUTUBE


def recording_key(build):
    """Resolve reviewed sheets to their replay. Never treat a pasted URL as a link."""
    if build.plan:
        return ""
    if build.source == "Replay" and re.fullmatch("[0-9a-f]{64}", build.origin):
        if build.track and build.track.signature != fingerprint(build):
            return ""
        return build.origin
    if is_game5(build):
        return GAME5_HASH
    profile = PROFILES.get(fingerprint(build))
    return profile[0] if profile else ""


def seconds(value):
    if re.fullmatch(r"[0-9]{1,7}", value):
        return int(value)
    if re.fullmatch(r"(?:[0-9]{1,3}:)?[0-9]{1,3}:[0-5][0-9]", value):
        parts = [int(x) for x in value.split(":")]
        if len(parts) == 2:
            return parts[0] * 60 + parts[1]
        if parts[1] < 60:
            return parts[0] * 3600 + parts[1] * 60 + parts[2]
    match = re.fullmatch(r"(?:([0-9]{1,3})h)?(?:([0-9]{1,5})m)?(?:([0-9]{1,7})s)?", value)
    if match and value:
        h, m, s = map(int, match.groups("0"))
        return h * 3600 + m * 60 + s
    raise ValueError("Use a start time like 12:34 or 1:02:03.")


@dataclass(frozen=True)
class Video:
    platform: str
    video_id: str
    start: int
    part: int = 1

    @property
    def clock(self):
        minutes, s = divmod(self.start, 60)
        h, m = divmod(minutes, 60)
        return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"

    @property
    def url(self):
        if self.platform == "YouTube":
            return f"https://www.youtube.com/watch?v={self.video_id}&t={self.start}s"
        if self.platform == "Bilibili":
            query = urlencode({"p": self.part, "t": self.start})
            return f"https://www.bilibili.com/video/{self.video_id}/?{query}"
        minutes, s = divmod(self.start, 60)
        h, m = divmod(minutes, 60)
        return f"https://www.twitch.tv/videos/{self.video_id}?t={h}h{m}m{s}s"


def parse_video(link, start="", *, require_time=False):
    """Drop tracking, playlist and redirect parameters. Never open the original string."""
    invalid = "Paste a YouTube video, Twitch recording or Bilibili BV link using HTTPS."
    link = link.strip()
    if len(link) > 4096 or not link.isascii() or any(c.isspace() for c in link):
        raise ValueError(invalid)
    url = urlsplit(link)
    if url.scheme != "https":
        raise ValueError(invalid)
    host = url.netloc.lower()
    params = parse_qs(url.query, keep_blank_values=True)
    fragment = parse_qs(url.fragment, keep_blank_values=True)
    times = [t for key in ("t", "start", "time_continue") for t in params.get(key, [])]
    times.extend(fragment.get("t", []))
    if len(times) > 1:
        raise ValueError("Use a link with a single start time.")
    if require_time and not start.strip() and not times:
        raise ValueError("Enter this map’s start time. Use 0:00 if it starts at the beginning.")
    offset = seconds(start.strip() or (times[0] if times else "0"))
    path = url.path.rstrip("/")
    if host in ("bilibili.com", "www.bilibili.com", "m.bilibili.com") and (
        match := re.fullmatch(r"/video/(BV[A-Za-z0-9]{10})", path)
    ):
        parts = params.get("p", ["1"])
        if len(parts) != 1 or not re.fullmatch(r"[1-9][0-9]{0,4}", parts[0]):
            raise ValueError("Use a single Bilibili part number.")
        return Video("Bilibili", match[1], offset, int(parts[0]))
    if host in ("twitch.tv", "www.twitch.tv", "m.twitch.tv") and (
        match := re.fullmatch(r"/videos/([0-9]{1,20})", path)
    ):
        return Video("Twitch", match[1], offset)
    if host in ("youtu.be", "www.youtu.be"):
        video_id = path.removeprefix("/")
    elif host in ("youtube.com", "www.youtube.com", "m.youtube.com"):
        if path == "/watch" and len(params.get("v", [])) == 1:
            video_id = params["v"][0]
        elif match := re.fullmatch(r"/(?:live|embed|shorts)/([^/]+)", path):
            video_id = match[1]
        else:
            raise ValueError(invalid)
    else:
        raise ValueError(invalid)
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise ValueError(invalid)
    return Video("YouTube", video_id, offset)


DEFAULTS = {digest: Video("YouTube", vid, start) for digest, (vid, start) in YOUTUBE.items()}
CHANNELS = {
    "c2IlcS7AHxM": "StarCraft Esports",
    "57PogIt1GMQ": "CranKy Ducklings",
    "BV1ps411x7h7": "WCS 2016 · Games 5–6",
    "U7nOTpKQbrs": "EWC Extra",
    "oKd0cMAwYxg": "EWC Extra",
    "wr2Eg4Srcoc": "EWC Extra",
    "8VfAcNgAXY4": "Esports World Cup · Stream A",
    "NX7vQimGvCU": "Esports World Cup · Stream A",
    "zKCom6YPouA": "ComeBackTV Lives",
    "694mhxfUR8Q": "ComeBackTV Lives",
}


@dataclass(frozen=True)
class Destination:
    title: str
    url: str
    clock: str = ""


@dataclass(frozen=True)
class CardLink:
    platform: str
    choices: tuple[Destination, ...]

    @property
    def label(self):
        if len(self.choices) == 1:
            choice = self.choices[0]
            if choice.clock:
                return f"{self.platform} · {choice.title} · {choice.clock}"
            return choice.title
        return f"{self.platform} · Choose from {len(self.choices)} recordings"


def card_links(origin, custom=None):
    """One icon per platform. An edited time takes priority on the same recording."""
    groups = {}
    if match := SC2LINKS.get(origin):
        groups["SC2Links"] = [
            Destination(
                "Open this series on SC2Links", f"https://www.sc2links.com/match/?match={match}"
            )
        ]
    recordings = [custom] if custom else []
    if video := DEFAULTS.get(origin):
        recordings.append(video)
    recordings.extend(Video(*args) for args in ALTERNATE_VIDEOS.get(origin, ()))
    seen = set()
    for video in recordings:
        key = video.platform, video.video_id, video.part
        if key in seen:
            continue
        seen.add(key)
        source = (
            "My video" if video is custom else CHANNELS.get(video.video_id, "Tournament broadcast")
        )
        part = f" · Part {video.part}" if video.platform == "Bilibili" else ""
        groups.setdefault(video.platform, []).append(
            Destination(source + part, video.url, video.clock)
        )
    return tuple(CardLink(platform, tuple(choices)) for platform, choices in groups.items())
