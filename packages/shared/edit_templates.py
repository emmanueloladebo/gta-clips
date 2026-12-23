"""
Premade clip finishing edits.

These sit on top of a clip's framing layout and headline. They are deliberately
implemented as a short post-render pass so the same edit can be applied to any
layout and can be changed later without touching the capture or scoring pipeline.
"""

EDIT_PUNCH_POP = "punch_pop"
EDIT_WHITE_FLARE = "white_flare"
EDIT_SPEAKER_SPOTLIGHT = "speaker_spotlight"

EDIT_STYLE_KEYS = (
    EDIT_PUNCH_POP,
    EDIT_WHITE_FLARE,
    EDIT_SPEAKER_SPOTLIGHT,
)

# Explicit values that mean "no finishing edit".
CLEAR_EDIT_VALUES = ("", "clean", "none", "off")

EDIT_TEMPLATE_META = (
    {
        "key": EDIT_PUNCH_POP,
        "name": "Punch Pop",
        "tagline": "Beat-synced bounce, flash cuts and a low thump",
        "description": (
            "A rhythmic camera punch with a subtle shake, sharpened colour pop, "
            "quick white flashes and a soft bass hit. Built for hooks, reactions "
            "and punchlines that need to land immediately."
        ),
        "best_for": "Hooks, reactions, funny moments",
        "demo": "/demos/punch-pop.mp4",
        "poster": "/demos/punch-pop.jpg",
    },
    {
        "key": EDIT_WHITE_FLARE,
        "name": "White Flare",
        "tagline": "Bloom, glossy grade and timed light bursts",
        "description": (
            "A dreamy bloom grade with lifted contrast, fine film grain, a soft "
            "vignette and double white light bursts on the beat. Adds polish and "
            "movement without hiding the moment."
        ),
        "best_for": "Emotional beats, reveals, aesthetic clips",
        "demo": "/demos/white-flare.mp4",
        "poster": "/demos/white-flare.jpg",
    },
    {
        "key": EDIT_SPEAKER_SPOTLIGHT,
        "name": "Speaker Spotlight",
        "tagline": "Face-tracked active speaker window above both guests",
        "description": (
            "A full-width top spotlight follows the guest who is actually "
            "speaking, tracked from their face and mouth movement, while the "
            "main screen keeps both guests visible edge to edge. When the "
            "speaker changes, the spotlight glides over with a white flare and "
            "a soft pop-whoosh."
        ),
        "best_for": "Two-guest lives, co-host banter, square/desktop frames",
        "demo": "/demos/speaker-spotlight.mp4",
        "poster": "/demos/speaker-spotlight.jpg",
    },
)


def normalize_edit_style(value) -> str | None:
    """Return a valid edit key, or None for clean/empty/invalid input."""
    if value is None:
        return None
    key = str(value).strip().lower()
    if key in EDIT_STYLE_KEYS:
        return key
    return None


def is_clear_edit_value(value) -> bool:
    if value is None:
        return False
    return str(value).strip().lower() in CLEAR_EDIT_VALUES
