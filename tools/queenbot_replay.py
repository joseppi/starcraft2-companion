"""Public entry points for the private worker and existing QueenBot tools.

The desktop can compile the same opening without shipping development tools.
"""

from companion.opponents.zerg import (
    EGGS,
    FOUNDATIONS,
    FPS,
    LAIR_LOOPS,
    MORPHS,
    QUEEN_LOOPS,
    RESEARCH,
    Goal,
    Point,
    compile_opening,
    foundation_xy,
    link_eggs,
    standard_start,
)

__all__ = [
    "EGGS",
    "FOUNDATIONS",
    "FPS",
    "LAIR_LOOPS",
    "MORPHS",
    "QUEEN_LOOPS",
    "RESEARCH",
    "Goal",
    "Point",
    "compile_opening",
    "foundation_xy",
    "link_eggs",
    "standard_start",
]
