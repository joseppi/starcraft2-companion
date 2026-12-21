"""Optional, read-only notes for one archived practice match."""

import re
from pathlib import Path
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISDIR, S_ISREG
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

MAX_REVIEW_BYTES = 8192


def plain_text(value):
    if not value.strip() or not value.isprintable() or "<" in value:
        raise ValueError("Expected plain text on one line.")
    return value


Text = Annotated[str, AfterValidator(plain_text)]


class ReviewRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class ReviewSide(ReviewRecord):
    pid: int = Field(ge=1, le=16)
    race: Literal["Terran", "Zerg", "Protoss"]
    player: Text = Field(max_length=64)
    strategy: Text = Field(max_length=80)
    opening: Text = Field(max_length=128)

    @property
    def label(self):
        return f"{self.race} · {self.player} · {self.strategy} · {self.opening}"


class Checkpoint(ReviewRecord):
    kind: Literal["opening", "economy", "formation", "contact", "wall", "reinforcement", "outcome"]
    frame: int = Field(ge=0)
    note: Text = Field(max_length=240)


class PracticeReview(ReviewRecord):
    version: int = Field(ge=1, le=1)
    origin: str = Field(pattern=r"^[a-f0-9]{64}$")
    map_name: Text = Field(max_length=128)
    trial: Text = Field(max_length=32)
    variant: Text | None = Field(default=None, max_length=48)
    end: int = Field(ge=1, le=2**31 - 1)
    sides: tuple[ReviewSide, ReviewSide]
    checkpoints: tuple[Checkpoint, ...] = Field(default=(), max_length=5)

    @property
    def title(self):
        left, right = self.sides
        variant = f" · {self.variant}" if self.variant else ""
        return f"{self.map_name} {self.trial} · Bots{variant} · {left.label} vs {right.label}"

    def matches_players(self, names, query):
        # A pasted title puts the opening and race on either side of "vs".
        if query.strip().casefold() == self.title.casefold():
            return True
        first, second = names
        a, b = (s.player.casefold() for s in self.sides)
        return (first in a and second in b) or (first in b and second in a)

    @model_validator(mode="after")
    def check_match(self):
        if self.sides[0].pid == self.sides[1].pid:
            raise ValueError("Two distinct players are required.")
        seen = set()
        previous = 0
        for point in self.checkpoints:
            if point.kind in seen or not previous <= point.frame <= self.end:
                raise ValueError("Checkpoints must be unique and in replay order.")
            previous = point.frame
            seen.add(point.kind)
        return self


def _review_folder(folder):
    try:
        root = Path(folder)
        if not root.is_absolute() or root.drive.startswith("\\\\"):
            return None
        reviews = root / "practice" / "bot-matches" / "reviews"
        for directory in (root, reviews.parents[1], reviews.parent, reviews):
            info = directory.lstat()
            attributes = getattr(info, "st_file_attributes", 0)
            if not S_ISDIR(info.st_mode) or attributes & FILE_ATTRIBUTE_REPARSE_POINT:
                return None
        return reviews
    except (OSError, ValueError, TypeError):
        return None


def _read(directory, cards):
    try:
        first, second = cards
        if not first.practice_match or not second.practice_match:
            return None
        if not re.fullmatch(r"[a-f0-9]{64}", first.origin):
            return None
        path = directory / f"{first.origin}.json"
        info = path.lstat()
        if (
            not S_ISREG(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT
            or info.st_nlink != 1
            or not 1 <= info.st_size <= MAX_REVIEW_BYTES
        ):
            return None
        with path.open("rb") as stream:
            data = stream.read(info.st_size + 1)
        if len(data) != info.st_size:
            return None
        review = PracticeReview.model_validate_json(data)
        for card, side in zip((first, second), review.sides, strict=True):
            if (
                review.origin != card.origin
                or review.map_name != card.map_name
                or review.end != card.frames
                or side.pid != card.pid
                or side.race != card.race
            ):
                return None
        return review
    except (OSError, ValueError, TypeError):
        return None


def load_review(folder, cards) -> PracticeReview | None:
    """Read only the digest-named local file. Missing or invalid notes never hide a game."""
    directory = _review_folder(folder)
    return _read(directory, cards) if directory else None


def load_reviews(folder, pairs) -> dict[str, PracticeReview]:
    """Check the directory once per history listing, even when no reviews exist."""
    directory = _review_folder(folder)
    if not directory:
        return {}
    return {review.origin: review for cards in pairs if (review := _read(directory, cards))}
