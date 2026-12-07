import re
import pytest

from workers.facecam_detector import FacecamDetector, select_twitch_facecam_track


@pytest.mark.parametrize(
    ("zone", "center"),
    [
        ("top_left", (0.18, 0.18)),
        ("middle_left", (0.18, 0.50)),
        ("bottom_left", (0.18, 0.82)),
        ("top_right", (0.82, 0.18)),
        ("middle_right", (0.82, 0.50)),
        ("bottom_right", (0.82, 0.82)),
    ],
)
def test_selects_persistent_small_face_in_each_twitch_webcam_zone(zone, center):
    samples = [
        (
            float(frame),
            [
                (center[0] + frame * 0.002, center[1], 0.002),
                (0.50, 0.50, 0.16),  # Large face in the watched video.
            ],
        )
        for frame in range(6)
    ]

    selected = select_twitch_facecam_track(samples)

    assert selected is not None
    assert selected[3] == zone
    assert selected[0] == pytest.approx(center[0] + 0.006)
    assert selected[1] == pytest.approx(center[1])


def test_persistent_webcam_beats_transient_reaction_face():
    samples = []
    for frame in range(8):
        faces = [(0.84, 0.84, 0.0025)]
        if frame == 3:
            faces.append((0.18, 0.18, 0.012))
        faces.append((0.50, 0.50, 0.12))
        samples.append((float(frame), faces))

    selected = select_twitch_facecam_track(samples)

    assert selected is not None
    assert selected[3] == "bottom_right"
    assert selected[:2] == pytest.approx((0.84, 0.84))


def test_ignores_faces_in_center_or_without_a_stable_zone():
    samples = [
        (0.0, [(0.50, 0.50, 0.02)]),
        (1.0, [(0.49, 0.51, 0.02)]),
        (2.0, [(0.52, 0.49, 0.02)]),
        (3.0, [(0.48, 0.50, 0.02)]),
    ]

    assert select_twitch_facecam_track(samples) is None


def test_facecam_crop_is_centered_on_selected_edge_face(tmp_path, monkeypatch):
    source = tmp_path / "stream.mp4"
    source.write_bytes(b"test")
    detector = FacecamDetector()
    monkeypatch.setattr(detector, "probe_dimensions", lambda _path: (1920, 1080))
    samples = [
        (float(frame), [(0.82, 0.82, 0.002), (0.50, 0.50, 0.15)])
        for frame in range(4)
    ]
    monkeypatch.setattr(detector, "_sample_all_faces", lambda *_args, **_kwargs: samples)

    crop, reason = detector.build_facecam_crop(str(source))

    match = re.fullmatch(r"crop=w=(\d+):h=(\d+):x=(\d+):y=(\d+)", crop or "")
    assert reason == "facecam"
    assert match is not None
    crop_w, crop_h, x, y = map(int, match.groups())
    assert x <= 0.82 * 1920 <= x + crop_w
    assert y <= 0.82 * 1080 <= y + crop_h


def test_facecam_crop_keeps_a_close_up_face_whole(tmp_path, monkeypatch):
    """A large webcam face must never be cropped shorter than the face itself."""
    source = tmp_path / "stream.mp4"
    source.write_bytes(b"test")
    detector = FacecamDetector()
    monkeypatch.setattr(detector, "probe_dimensions", lambda _path: (1920, 1080))
    samples = [(float(frame), [(0.82, 0.50, 0.04)]) for frame in range(4)]
    monkeypatch.setattr(detector, "_sample_all_faces", lambda *_args, **_kwargs: samples)

    crop, reason = detector.build_facecam_crop(str(source), target_ratio=1080 / 480)

    match = re.fullmatch(r"crop=w=(\d+):h=(\d+):x=(\d+):y=(\d+)", crop or "")
    assert reason == "facecam"
    assert match is not None
    crop_w, crop_h, x, y = map(int, match.groups())
    face_w = (0.04 ** 0.5) * 1920
    # A 2.25:1 panel needs a wider crop to keep the head, but never a cut face.
    assert crop_h >= face_w * 1.35
    assert x <= 0.82 * 1920 <= x + crop_w
    assert y <= 0.50 * 1080 <= y + crop_h
