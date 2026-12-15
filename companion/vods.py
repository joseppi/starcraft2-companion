"""Replay-specific video links. Only canonical video URLs reach the desktop opener."""

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlencode, urlsplit

from .tournament_vods import YOUTUBE

# Direct links for manual research. No requests are issued while browsing the catalog.
TOURNAMENTS = {
    "hsc29": ("HomeStory_Cup/29", 879),
    "hsc28": ("HomeStory_Cup/28", 866),
    "hangzhou26": ("Thunderfire_SC2_Allstar/2025", 867),
    "fel25": ("FEL_Cracov_2025", None),
    "ewc25": ("Esports_World_Cup/2025", 852),
    "hsc27": ("HomeStory_Cup/27", 853),
    "dallas25": ("2025_DreamHack/Dallas", 848),
    "hsc26": ("HomeStory_Cup/26", 820),
    "ewc24": ("Esports_World_Cup/2024", 803),
    "hsc25": ("HomeStory_Cup/25", 802),
    "spring24": ("ESL_Pro_Tour/2023/24/Masters/Spring", 795),
    "kat24": ("IEM_Katowice/2024", 784),
    "hsc24": ("HomeStory_Cup/24", 783),
}


def sources(event, build):
    if event in TOURNAMENTS:
        page, listing = TOURNAMENTS[event]
        yield "Liquipedia", f"https://liquipedia.net/starcraft2/{page}#VODs"
        if listing:
            yield "SC2Links", f"https://www.sc2links.com/tournament/?t_id={listing}"
    tournament = build.creator.replace(" · ", " ")
    if event == "hangzhou26":
        tournament = "Thunderfire All-Star 2025"
    query = f"SC2 {tournament} {build.player} vs {build.track.opponent}"
    yield "Search YouTube", "https://www.youtube.com/results?" + urlencode({"search_query": query})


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

    @property
    def clock(self):
        minutes, s = divmod(self.start, 60)
        h, m = divmod(minutes, 60)
        return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"

    @property
    def url(self):
        if self.platform == "YouTube":
            return f"https://www.youtube.com/watch?v={self.video_id}&t={self.start}s"
        minutes, s = divmod(self.start, 60)
        h, m = divmod(minutes, 60)
        return f"https://www.twitch.tv/videos/{self.video_id}?t={h}h{m}m{s}s"


def parse_video(link, start=""):
    """Drop tracking, playlist and redirect parameters. Never open the original string."""
    invalid = "Paste an HTTPS YouTube video or Twitch /videos/ link."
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
    offset = seconds(start.strip() or (times[0] if times else "0"))
    path = url.path.rstrip("/")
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
