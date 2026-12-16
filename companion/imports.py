import hashlib
import io
import re
import time
from functools import lru_cache
from pathlib import Path
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from . import research
from .model import ADDONS, PARENTS, STRUCTURES, Build, Cue, seed
from .planning.benchmarks import fingerprint
from .planning.profiles import REPLAY_DEFAULTS
from .planning.spec import LOOPS

MAX_REPLAY = 16 * 1024 * 1024
URL = re.compile(
    r"(?i:https://(?:(?:lotv|www)\.)?spawningtool\.com)/(?:build/[1-9]\d{0,9}(?:/playable)?|[1-9]\d{0,9})/?",
    re.ASCII,
)
# Each field separator may consume one tab. A second tab means an empty cell.
ROW = re.compile(r"^(?:(\d{1,3})(?: *\t *| +))?(\d{1,3}):([0-5]\d(?:\.\d+)?)(?=\s|$)")
ALIASES = {s.lower().replace(" ", ""): (s, "") for s in STRUCTURES}
ALIASES.update({(p + a).lower().replace(" ", ""): (a, p) for p in PARENTS for a in ADDONS})
for short, long in {
    "depot": "supplydepot",
    "rax": "barracks",
    "cc": "commandcenter",
    "orbital": "orbitalcommand",
    "ebay": "engineeringbay",
    "refineryrich": "refinery",
    "richrefinery": "refinery",
    "oc": "orbitalcommand",
    "surveillancestation": "orbitalcommand",
    "raxreactor": "barracksreactor",
    "raxtechlab": "barrackstechlab",
}.items():
    ALIASES[short] = ALIASES[long]


def _numbered_label(key):
    """Keep add-on parent IDs. Review computes expansion numbers from the cue order."""
    if re.fullmatch(r"(?:commandcenter|cc)#\d+", key):
        return "commandcenter", ""
    if match := re.fullmatch(r"([a-z]+)(#\d+)(reactor|techlab)", key):
        alias = match[1] + match[3]
        if alias in ALIASES and ALIASES[alias][1]:
            return alias, match[2]
    return key, ""


def _without_annotations(actions):
    """Ignore separators inside notes but keep later actions on the same row."""
    if "(" not in actions:
        return actions
    result = []
    depth = 0
    for char in actions:
        if char == "(":
            depth += 1
        elif char == ")" and depth:
            depth -= 1
        elif not depth:
            result.append(char)
    if depth:
        raise ValueError("Check the closing parenthesis in the copied actions.")
    return "".join(result)


def _before_spaced_notes(actions):
    """Keep wide spacing inside action names, but discard notes such as 'then, Barracks'."""
    for gap in re.finditer(r" {3,}", actions):
        left, right = actions[: gap.start()], actions[gap.end() :]
        if not left or left.endswith((",", ";", "+")) or right.startswith((",", ";", "+")):
            continue
        current = re.split(r"[,;+]", left)[-1]
        tail = re.split(r"[,;+]| {3,}", right)[0]
        key = re.sub(r"#\d+|[\s_-]", "", (current + tail).lower())
        key = re.sub(r"^\d+[x×]|[x×]\d+$", "", key)
        if (
            right.startswith("#")
            or any(alias.startswith(key) for alias in ALIASES)
            or re.match(r"[x×]\s*\d", right, re.IGNORECASE)
        ):
            continue
        return left
    return actions


def parse_rows(rows, *, pasted=False, **metadata):
    cues = []
    ignored = 0
    for supply, at, actions in rows:
        if len(actions) > 2048:
            raise ValueError("A copied action is too long.")
        # Preserve numbered parents and dubious add-on labels for review.
        actions = re.split(
            r"(?i)\s+(?:[-–—/]|#(?!\d|\S*\s+(?:reactor|tech[\s_-]*lab)\b))",
            _without_annotations(actions),
            1,
        )[0]
        if pasted:
            actions = _before_spaced_notes(actions)
        actions = re.sub(r"(?i)\b(weapons|armor|plating)\s*\+(?=[123]\b)", r"\1 ", actions)
        for part in re.split(r"[,;+]", actions):
            clean = " ".join(part.split())
            if not clean:
                continue
            if len(cues) >= 3000:
                raise ValueError("Too many actions")
            count = 1
            match = re.fullmatch(r"(.+?)\s*[x×]\s*(\d+)", clean, re.IGNORECASE) or re.fullmatch(
                r"(\d+)\s*[x×]\s*(.+)", clean, re.IGNORECASE
            )
            if match:
                a, b = match.groups()
                count, clean = (int(a), b) if a.isdigit() else (int(b), a)
                if not 1 <= count <= 200:
                    raise ValueError("Invalid repeat count")
            key, parent_id = _numbered_label(re.sub(r"[\s_-]", "", clean.lower()))
            tech = research.ALIASES.get(research.key(clean))
            if tech:
                if len(cues) + count > 3000:
                    raise ValueError("Too many actions")
                cues.extend(Cue(at=at, structure=tech, supply=supply) for _ in range(count))
                continue
            if key not in ALIASES and "#" not in key:
                # A space-aligned notes column can follow the action in plain text.
                prefix = re.split(r"\s{3,}", part.strip(), 1)[0]
                first = "".join(prefix.lower().split())
                if first in ALIASES:
                    key = first
            if key not in ALIASES:
                if re.search(
                    r"depot|barracks|commandcenter|refinery|reactor|techlab|engineeringbay|starport|factory",
                    key,
                ) and not re.search("lift|land|lower|raise|swap|cancel", key):
                    cues.append(
                        Cue(
                            at=at,
                            structure=clean[:60],
                            supply=supply,
                            enabled=False,
                            warning="Unrecognized action",
                        )
                    )
                else:
                    ignored += count
                continue
            kind, parent = ALIASES[key]
            missing = kind in ADDONS and not parent
            if len(cues) + count > 3000:
                raise ValueError("Too many actions")
            cues.extend(
                Cue(
                    at=at,
                    structure=kind,
                    parent=parent,
                    parent_id=parent_id,
                    supply=supply,
                    enabled=not missing,
                    warning="Missing parent" if missing else "",
                )
                for _ in range(count)
            )
    if not any(c.resolved for c in cues):
        raise ValueError("No timed Terran actions found. Paste rows like 14  0:17  Supply Depot.")
    return Build(cues=cues, ignored=ignored, **metadata)


def copied_table(html):
    """Keep only the three timed columns. Never interpret links or inline images."""
    if len(html) > 500_000:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    tables = []
    for table in soup.select("table"):
        rows = []
        for tr in table.select("tr"):
            cells = tr.find_all("td", recursive=False)
            if len(cells) >= 3:
                supply, when, action = [" ".join(c.stripped_strings) for c in cells[:3]]
                if re.fullmatch(r"\d{1,3}:[0-5]\d(?:\.\d+)?", when):
                    rows.append("\t".join((supply, when, " ".join(action.split()))))
        if rows:
            tables.append("\n".join(rows))
    if len(tables) > 1:
        raise ValueError("Copy the rows for one player at a time.")
    return tables[0] if tables else ""


def paste(text):
    if len(text) > 200000:
        raise ValueError("Paste up to 200,000 characters.")
    rows = []
    for number, line in enumerate(text.splitlines(), 1):
        if len(line) > 4096:
            raise ValueError("A copied row is too long.")
        line = re.sub(r"[^\S\t]", " ", line).lstrip()
        m = ROW.match(line)
        if not m and re.match(r"\d+(?: *\t|:| +\d)", line):
            raise ValueError(f"Line {number} needs a valid time such as 1:30 before the action.")
        if m:
            supply, mins, sec = m.groups()
            fields = line[m.end() :].lstrip(" ").removeprefix("\t").split("\t")
            actions = fields[0].strip()
            if not actions:
                raise ValueError(f"Line {number} is missing an action after the time.")
            # Some copied combined actions wrap after a separator into the next cell.
            for continuation in fields[1:]:
                if not actions.endswith((",", ";", "+")) or not continuation.strip():
                    break
                actions += " " + continuation.strip()
            rows.append(
                (
                    int(supply) if supply else None,
                    int(mins) * 60 + float(sec),
                    actions,
                )
            )
    return [parse_rows(rows, pasted=True, name="Pasted opening")]


def parse_page(html, url):
    soup = BeautifulSoup(html, "html.parser")
    title = soup.find("h1") or soup.title
    name = title.get_text(" ", strip=True)[:140] if title else "Imported opening"
    tables = soup.select('table[id^="build-"],table#playable-build-order,table.build-table')
    author = soup.select_one('a[href*="contributor="]')
    choices = []
    for table in tables:
        heading = (
            table.parent.find("h3") if table.parent.get("id", "").startswith("player-") else None
        )
        matchup = "TvX"
        player = ""
        if heading:
            race = heading.find("img", alt=True)
            if race and race["alt"] != "Terran":
                continue
            player = heading.get_text(" ", strip=True).split("- Winner!")[0].strip()
            if len(tables) == 2:
                other = tables[1] if table is tables[0] else tables[0]
                img = other.parent.select_one("h3 img[alt]")
                if img and img["alt"] in ("Zerg", "Terran", "Protoss"):
                    matchup = "Tv" + img["alt"][0]
        elif m := re.search(r"\b([TPZ])v([ZTPX])\b", name):
            if m[1] != "T":
                continue
            matchup = m[0]
        rows = []
        for tr in table.select("tr"):
            cells = tr.find_all("td", recursive=False)
            if len(cells) < 3:
                continue
            supply, when, action = [c.get_text(" ", strip=True) for c in cells[:3]]
            if not re.fullmatch(r"\d{1,3}:[0-5]\d(?:\.\d+)?", when):
                continue
            mins, sec = when.split(":")
            rows.append(
                (int(supply) if supply.isdigit() else None, 60 * int(mins) + float(sec), action)
            )
        if not rows:
            continue
        try:
            build = parse_rows(
                rows,
                name=(f"{player} · {name}" if player and matchup == "TvT" else name)[:140],
                source="Spawning Tool",
                origin=url,
                player=player,
                matchup=matchup,
            )
        except ValueError as exc:
            if str(exc).startswith("No timed"):
                continue
            raise
        if author and not heading:
            build.creator = author.get_text(strip=True)[:100]
        if re.fullmatch(r"https://[^/]+/23543/?", url) and player == "ByuN":
            reference = seed()
            build.cutoff = reference.cutoff
            build.map_name = reference.map_name
            for cue in build.cues:
                if cue.parent == "Barracks" and not cue.parent_id:
                    cue.parent_id = next(
                        (
                            c.parent_id
                            for c in reference.cues
                            if (c.at, c.structure) == (cue.at, cue.structure)
                        ),
                        "",
                    )
        choices.append(build)
    if not choices:
        raise ValueError("No supported Terran table. Try copying the timed rows into Paste.")
    return choices


def fetch(url, transport=None):
    url = url.strip().partition("#")[0]
    if not URL.fullmatch(url):
        raise ValueError("Use an HTTPS Spawning Tool build or match URL.")
    if transport is not None:
        return _fetch_page(url, transport)
    # Review dialogs edit their builds. Never hand a cached instance to the editor.
    builds = _recent_page(url.lower(), int(time.monotonic() // 300))
    return [build.model_copy(deep=True) for build in builds]


@lru_cache(maxsize=16)
def _recent_page(url, interval):
    return _fetch_page(url, None)


def _fetch_page(url, transport):
    deadline = time.monotonic() + 18
    try:
        with httpx.Client(timeout=6, trust_env=False, transport=transport) as client:
            for _ in range(5):
                if not URL.fullmatch(url):
                    raise ValueError("Use an HTTPS Spawning Tool build or match URL.")
                url = url.lower()
                with client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response:
                    if response.is_redirect:
                        url = urljoin(url, response.headers.get("location", ""))
                        continue
                    response.raise_for_status()
                    data = bytearray()
                    for block in response.iter_bytes():
                        data.extend(block)
                        if len(data) > 4_000_000 or time.monotonic() > deadline:
                            raise ValueError("Page too large or slow. Paste rows instead.")
                    return parse_page(data.decode("utf8", errors="replace"), url)
    except httpx.HTTPError as exc:
        raise ValueError("Cannot load this page. Check the URL or paste timed rows.") from exc
    raise ValueError("Too many redirects. Paste rows instead.")


def replay_path(file, *, folder=None):
    path = Path(file)
    if path.suffix.lower() != ".sc2replay":
        raise ValueError("Choose a .SC2Replay file.")
    with path.open("rb") as stream:
        return replay(stream.read(MAX_REPLAY + 1), folder=folder)


def decode_replay(data, *, tracker=None):
    if len(data) > MAX_REPLAY or data[:3] != b"MPQ":
        raise ValueError("Invalid replay or larger than 16 MB.")
    import mpyq
    from sc2reader.factories import SC2Factory

    from .producer_replay import ProducerReplay

    try:
        archive = mpyq.MPQArchive(io.BytesIO(data), listfile=False)
        if sum(b.size for b in archive.block_table) > 128 * 1024 * 1024:
            raise ValueError()
        # Discovery needs raw tracker events, not commands or engine plugins.
        options = {"load_level": 3, "engine": None} if tracker else {"load_level": 4}
        game = SC2Factory().load(
            tracker or ProducerReplay, io.BytesIO(data), load_map=False, **options
        )
    except Exception as exc:
        raise ValueError("Cannot read this replay. Check the file and game version.") from exc
    if game.speed != "Faster" or game.expansion != "LotV":
        raise ValueError("Only Legacy of the Void on Faster is supported.")
    return game


def replay(data, *, folder=None):
    game = decode_replay(data)
    builds = replay_builds(game, data)
    if folder:
        from .map_depot import remember_map

        remember_map(folder, builds[0].origin, getattr(game, "map_hash", None))
    return builds


def replay_builds(game, data):
    digest = hashlib.sha256(data).hexdigest()
    result = []
    for p in game.players:
        if p.play_race != "Terran":
            continue
        cues = events(game.events, p.pid, game.base_build)
        if not cues:
            continue
        vs = "X"
        opponent = ""
        if len(game.players) == 2:
            enemy = next(other for other in game.players if other.pid != p.pid)
            opponent = enemy.name
            if enemy.play_race in ("Terran", "Zerg", "Protoss"):
                vs = enemy.play_race[0]
        cutoff = 300
        if (
            p.name == "ByuN"
            and vs == "Z"
            and opponent == "Dark"
            and game.map_name == "King Sejong Station LE"
        ):
            reference = seed()
            opening = [c for c in cues if c.enabled and c.at < reference.cutoff]
            if len(opening) == len(reference.visible) and all(
                (a.structure, a.parent) == (b.structure, b.parent) and abs(a.at - b.at) < 2
                for a, b in zip(opening, reference.visible, strict=True)
            ):
                cutoff = reference.cutoff
        result.append(
            Build(
                cutoff=cutoff,
                name=f"{p.name} · {game.map_name}"[:140],
                source="Replay",
                origin=digest,
                map_name=game.map_name,
                version=game.release_string,
                player=p.name,
                team=p.team.number,
                matchup="Tv" + vs,
                cues=cues,
            )
        )
        imported = result[-1]
        if preset := REPLAY_DEFAULTS.get(fingerprint(imported)):
            imported.name, imported.cutoff = preset
        if len(game.players) == 2:
            from .planning.inspection import inspect_opening

            try:
                inspect_opening(game, p, imported)
                if imported.track and not preset and cutoff == 300:
                    # The default can't extend past the last observed frame.
                    end = int(imported.track.end / LOOPS)
                    if 0 < end < cutoff and any(c.at < end for c in imported.visible):
                        imported.cutoff = end
            except (KeyError, ValueError, AttributeError, IndexError):
                # Unsupported event variants must not break plain timing imports.
                imported.track = None
    if not result:
        raise ValueError("No Terran player with recorded construction starts.")
    return result


def events(stream, pid, base_build=None):
    from .planning.producers import UPGRADE_LOOPS

    # A completed morph changes type once. Landing changes it again without an upgrade.
    durations = UPGRADE_LOOPS
    commands = {k: [] for k in durations}
    starts = {}
    owners = {}
    completed = set()
    changed = set()
    dead = set()
    result = []
    production = {}
    pending = {}
    counts = dict.fromkeys(PARENTS, 0)
    for ordinal, event in enumerate(stream):
        name = event.name
        frame = event.frame
        tag = getattr(event, "unit_id", None)
        kind = getattr(event, "unit_type_name", "")
        if name in ("UnitInitEvent", "UnitBornEvent"):
            owners[tag] = event.control_pid
            if (
                name == "UnitInitEvent"
                and frame
                and event.control_pid == pid
                and kind.lower() in ALIASES
            ):
                loc = getattr(event, "location", None)
                parent_id = ""
                if kind in PARENTS:
                    counts[kind] += 1
                    if loc:
                        production[tag] = (kind, loc, counts[kind])
                elif loc and ALIASES[kind.lower()][1]:
                    # Only use known stationary parents. Flying invalidates the initial location.
                    matches = [
                        idx
                        for p, (x, y), idx in production.values()
                        if p == ALIASES[kind.lower()][1] and (x + 3, y) == loc
                    ]
                    if len(matches) == 1:
                        parent_id = f"#{matches[0]}"
                starts[tag] = (frame, kind, ordinal, parent_id)
        elif name == "UnitDoneEvent":
            completed.add(tag)
        elif name == "UnitDiedEvent":
            dead.add(tag)
            production.pop(tag, None)
        elif name == "UnitTypeChangeEvent" and kind.endswith("Flying"):
            production.pop(tag, None)
        elif (
            name == "UnitTypeChangeEvent"
            and kind in durations
            and owners.get(tag) == pid
            and tag not in changed
        ):
            changed.add(tag)
            target = frame - durations[kind]
            options = [pair for pair in commands[kind] if abs(pair[0] - target) <= 4]
            if options:
                t, order = min(options, key=lambda pair: abs(pair[0] - (target + 1)))
                commands[kind].remove((t, order))
                result.append(Cue(at=t / 22.4, order=order, structure=ALIASES[kind.lower()][0]))
            else:
                result.append(
                    Cue(
                        at=frame / 22.4,
                        order=ordinal,
                        structure=kind,
                        enabled=False,
                        warning="Completion only · start uncertain",
                    )
                )
        elif getattr(getattr(event, "player", None), "pid", getattr(event, "pid", None)) == pid:
            ability = getattr(event, "ability_name", "") or ""
            if name == "UpgradeCompleteEvent":
                tech = research.COMPLETIONS.get(research.key(event.upgrade_type_name))
                attempts = pending.pop(tech, [])
                if len(attempts) == 1 and not attempts[0].warning:
                    attempts[0].enabled = True
                continue
            tech = research.COMMANDS.get(ability)
            if not ability and base_build == 47185 and name == "BasicCommandEvent":
                # sc2reader lacks research names for Game 5's protocol.
                tech = research.LEGACY_COMMANDS.get((event.ability_link, event.command_index))
            if tech:
                queued = (getattr(event, "flag", None) or {}).get("queued")
                cue = Cue(
                    at=frame / 22.4,
                    order=ordinal,
                    structure=tech,
                    enabled=False,
                    warning="Queued research · check start" if queued else "",
                )
                pending.setdefault(tech, []).append(cue)
                result.append(cue)
            if ability.startswith("UpgradeTo") and ability[9:] in commands:
                commands[ability[9:]].append((frame, ordinal))
    for cue in result:
        if not cue.enabled and not cue.warning:
            cue.warning = "Research start unconfirmed"
    for tag, (frame, kind, order, parent_id) in starts.items():
        structure, parent = ALIASES[kind.lower()]
        ok = tag in completed
        warning = "" if ok else "Canceled or destroyed" if tag in dead else "Unfinished"
        if structure in ADDONS and not parent:
            ok = False
            warning = "Missing parent"
        result.append(
            Cue(
                at=frame / 22.4,
                order=order,
                parent_id=parent_id,
                structure=structure,
                parent=parent,
                enabled=ok,
                warning=warning,
            )
        )
    return sorted(result, key=lambda c: (c.at, c.order))
