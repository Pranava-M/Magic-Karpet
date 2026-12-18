"""Tests for Magic Karpet's image pipeline, using synthetic frames instead of a webcam."""
import importlib.util
import itertools
from pathlib import Path

import cv2
import numpy as np
import pytest

spec = importlib.util.spec_from_file_location("magic", Path(__file__).resolve().parents[1] / "magic karpet" / "magic.py")
magic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(magic)

H, W = 240, 320
CLOTH = (slice(70, 170), slice(110, 210))   # where the cloth is held


def scenery():
    """A textured, low-saturation background that matches no cloth colour."""
    y, x = np.mgrid[0:H, 0:W]
    grey = (90 + 60 * np.sin(x / 17.0) * np.cos(y / 23.0)).astype(np.uint8)
    return cv2.merge([grey, (grey * 0.9).astype(np.uint8), (grey * 0.8).astype(np.uint8)])


def cloth_bgr(color_key):
    """A pure BGR colour from the middle of the profile's first HSV range."""
    (lo, hi) = magic.COLOR_PROFILES[color_key]["ranges"][0]
    hsv = np.uint8([[[(lo[0] + hi[0]) // 2, 220, 200]]])
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)[0, 0]


def ready_state(color_key, background):
    state = magic.create_initial_state()
    state.update(color_key=color_key, color_profile=magic.COLOR_PROFILES[color_key],
                 show_hud=False, background=background, bg_captured=True)
    return state


@pytest.mark.parametrize("color_key", list(magic.COLOR_PROFILES))
def test_cloth_becomes_invisible(color_key):
    bg_raw = scenery()
    frame = bg_raw.copy()
    frame[CLOTH] = cloth_bgr(color_key)
    state = ready_state(color_key, cv2.flip(bg_raw, 1))   # the app stores the mirrored background
    out = magic.process_frame(frame, state)

    region = (CLOTH[0], slice(W - CLOTH[1].stop, W - CLOTH[1].start))   # mirrored cloth position
    inner = tuple(slice(s.start + 15, s.stop - 15) for s in region)
    expected = cv2.flip(bg_raw, 1)[inner].astype(int)
    assert np.abs(out[inner].astype(int) - expected).mean() < 25, "cloth was not replaced by the background"
    assert state["coverage_pct"] > 5


def test_every_effect_combination_renders():
    bg = scenery()
    frame = bg.copy()
    frame[CLOTH] = cloth_bgr("red")
    names = ["effect_edge", "effect_ghost", "effect_glitch", "effect_thermal", "effect_night"]
    for flags in itertools.product([False, True], repeat=len(names)):
        state = ready_state("red", cv2.flip(bg, 1))
        state.update(dict(zip(names, flags)), show_hud=True, debug_mode=flags[0])
        for _ in range(3):
            out = magic.process_frame(frame, state)
            state["frame_count"] += 1
        assert out.shape == frame.shape and out.dtype == np.uint8


class FakeCamera:
    def __init__(self, frames):
        self.frames = list(frames)
    def read(self):
        if not self.frames:
            return False, None
        f = self.frames.pop(0)
        return (f is not None), f


@pytest.fixture()
def no_windows(monkeypatch):
    for name in ("namedWindow", "imshow", "destroyWindow", "destroyAllWindows"):
        monkeypatch.setattr(magic.cv2, name, lambda *a, **k: None)
    monkeypatch.setattr(magic.cv2, "waitKey", lambda *a: -1)
    monkeypatch.setattr(magic.time, "sleep", lambda s: None)


def test_background_is_not_darkened_by_dropped_frames(no_windows):
    bright = np.full((H, W, 3), 200, np.uint8)
    camera = FakeCamera([None] * 10 + [bright] * 20)   # webcams often drop frames while warming up
    background = magic.capture_background(camera, num_frames=30)
    assert abs(float(background.mean()) - 200) < 1


def test_main_loop_stops_when_the_camera_disconnects(no_windows, monkeypatch):
    monkeypatch.setattr(magic.cv2, "getWindowProperty", lambda *a: 1)
    state = ready_state("red", scenery())
    camera = FakeCamera([scenery()] * 3)      # then it stops sending frames
    magic.main_loop(camera, state)            # must return instead of retrying forever
    assert state["frame_count"] == 3
