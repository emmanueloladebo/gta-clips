"""Guest-tile filler: finds an empty guest tile and draws an avatar card into it."""
import os
import subprocess
import tempfile
from pathlib import Path

import pytest

from workers.guest_tile import (
    GuestOverlay,
    GuestTile,
    detect_empty_tiles,
    load_avatar_from_bytes,
    render_tile,
)


def _make_video(path: Path, width=1280, height=720, guest_fraction=0.5, duration=2):
    """A frame split into a black guest tile and a coloured host side."""
    guest_w = int(width * guest_fraction)
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i", f"color=c=0x2a3a4a:size={width}x{height}:duration={duration}",
        "-vf", f"drawbox=x=0:y=0:w={guest_w}:h={height}:color=black:t=fill",
        "-c:v", "libx264", "-preset", "ultrafast", str(path),
    ]
    subprocess.run(cmd, check=True, timeout=60)
    return guest_w


def _frame_from(video: Path, out: Path, at=1.0):
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-ss", str(at), "-i", str(video),
         "-frames:v", "1", str(out)],
        check=True, timeout=60,
    )
    return out


@pytest.fixture
def split_frame(tmp_path):
    video = tmp_path / "split.mp4"
    guest_w = _make_video(video)
    frame = _frame_from(video, tmp_path / "frame.jpg")
    return frame, guest_w, 1280, 720


def test_detects_the_black_guest_tile(split_frame):
    frame, guest_w, width, height = split_frame
    tiles = detect_empty_tiles(str(frame))
    assert tiles, "an empty guest tile should be found"
    tile = tiles[0]
    # Within a few pixels of the drawn rectangle.
    assert abs(tile.x) <= 8
    assert abs(tile.w - guest_w) <= 12
    assert tile.emptiness >= 0.96


def test_normal_footage_is_not_treated_as_a_guest_tile(tmp_path):
    """A merely dark scene must never get an avatar card painted on it."""
    from PIL import Image

    plain = Image.new("RGB", (1280, 720), (90, 70, 55))
    path = tmp_path / "plain.jpg"
    plain.save(path)
    assert detect_empty_tiles(str(path)) == []

    dim = Image.new("RGB", (1280, 720), (18, 16, 15))  # dark but not the tile case
    dim_path = tmp_path / "dim.jpg"
    dim.save(dim_path)
    # A whole dark frame is not a *tile*: it has no bounded region beside content.
    tiles = detect_empty_tiles(str(dim_path))
    assert all(tile.w < 1280 * 0.95 for tile in tiles)


def test_card_renders_avatar_ring_and_handle():
    from PIL import Image

    avatar = Image.new("RGB", (200, 200), (150, 95, 70))
    tile = GuestTile(x=0, y=0, w=300, h=500, emptiness=1.0)
    overlay = GuestOverlay(tile=tile, handle="khayrah029", avatar=avatar)
    card = render_tile(overlay, 1080, 1920, pulse=0.5)
    assert card.size == (300, 500)
    # Something was actually drawn (the tile is transparent before rendering).
    assert card.getbbox() is not None


def test_card_without_avatar_still_draws_handle():
    tile = GuestTile(x=0, y=0, w=300, h=500, emptiness=1.0)
    card = render_tile(GuestOverlay(tile=tile, handle="guest", avatar=None), 1080, 1920)
    assert card.size == (300, 500)
    assert card.getbbox() is not None


def test_avatar_bytes_that_are_not_an_image_are_ignored():
    assert load_avatar_from_bytes(b"not an image") is None
