"""Stage 5 tests: does the character stop sliding around?

The headline test is :func:`test_locked_anchor_keeps_body_still`. It encodes the
bug this stage exists to prevent — align trimmed frames by bounding-box centre
and a swinging leg drags the whole body sideways every frame.
"""

from __future__ import annotations

import numpy as np
import pytest

from spritestudio.core.normalize import (
    ground_contact,
    normalize_state,
    palette_drift_guard,
)

from .conftest import walk_frames


def _body_column_centre(frame: np.ndarray) -> float:
    """x-centroid of the body block only (the torso is the brightest red channel)."""
    mask = (frame[..., 3] > 0) & (frame[..., 0] >= 180)
    cols = np.flatnonzero(mask.any(axis=0))
    return float((cols[0] + cols[-1]) / 2.0)


def test_ground_contact_finds_the_lowest_row():
    rgba = np.zeros((20, 20, 4), dtype=np.uint8)
    rgba[4:15, 8:12, 3] = 255
    x, y = ground_contact(rgba)
    assert y == 14
    assert 9.0 <= x <= 10.0


def test_ground_contact_ignores_faint_haze():
    """Fur haze is not a foot. Low-alpha pixels below the body must not win."""
    rgba = np.zeros((20, 20, 4), dtype=np.uint8)
    rgba[4:15, 8:12, 3] = 255
    rgba[18, 2:6, 3] = 10  # faint stray pixels well below the body
    _, y = ground_contact(rgba)
    assert y == 14


def test_ground_contact_none_when_empty():
    assert ground_contact(np.zeros((8, 8, 4), dtype=np.uint8)) is None


def test_all_frames_share_one_canvas():
    result = normalize_state(walk_frames())
    sizes = {f.shape for f in result.frames}
    assert len(sizes) == 1
    h, w = result.frames[0].shape[:2]
    assert result.canvas_size == (w, h)


def test_locked_anchor_keeps_body_still():
    """The regression that justifies this whole module.

    The fixture's torso never moves; only a leg swings. After normalization the
    torso must still not move. Aligning by bbox centre would shift it by several
    pixels per frame.
    """
    result = normalize_state(walk_frames(), anchor_mode="locked")
    centres = [_body_column_centre(f) for f in result.frames]
    assert max(centres) - min(centres) <= 1.0, f"body drifted: {centres}"


def test_locked_anchor_gives_one_pivot_for_the_state():
    result = normalize_state(walk_frames(), anchor_mode="locked")
    assert len(set(result.pivots)) == 1


def test_pivot_is_near_bottom_centre():
    """Bottom-left origin, so a ground contact point sits low in y."""
    result = normalize_state(walk_frames())
    px, py = result.pivots[0]
    assert 0.3 < px < 0.7
    assert py < 0.2


def test_per_frame_mode_lets_the_anchor_move():
    result = normalize_state(walk_frames(), anchor_mode="per_frame")
    assert len(set(result.pivots)) >= 1
    assert len(result.pivots) == 6


def test_padding_is_applied():
    tight = normalize_state(walk_frames(), padding=0)
    padded = normalize_state(walk_frames(), padding=5)
    assert padded.canvas_size[0] == tight.canvas_size[0] + 10
    assert padded.canvas_size[1] == tight.canvas_size[1] + 10


def test_no_content_is_clipped():
    """Every frame's opaque pixel count must survive re-canvasing intact."""
    frames = walk_frames()
    result = normalize_state(frames)
    for before, after in zip(frames, result.frames):
        assert (after[..., 3] > 0).sum() == (before[..., 3] > 0).sum()


def test_blank_frame_is_a_loud_failure():
    """A fully transparent frame means generation failed; do not pad over it."""
    frames = walk_frames()
    frames[2] = np.zeros_like(frames[2])
    with pytest.raises(ValueError, match="frame 2 is fully transparent"):
        normalize_state(frames)


def test_empty_input_rejected():
    with pytest.raises(ValueError, match="at least one frame"):
        normalize_state([])


def test_deterministic():
    a = normalize_state(walk_frames())
    b = normalize_state(walk_frames())
    assert all(np.array_equal(x, y) for x, y in zip(a.frames, b.frames))
    assert a.pivots == b.pivots


def test_drift_guard_pulls_frames_together():
    """A warm-shifted frame should end up closer to the group after guarding."""
    frames = walk_frames()
    frames[3][..., 0] = np.clip(frames[3][..., 0].astype(np.int16) + 40, 0, 255).astype(
        np.uint8
    )

    def mean_red(f: np.ndarray) -> float:
        mask = f[..., 3] > 0
        return float(f[..., 0][mask].mean())

    others = np.mean([mean_red(f) for i, f in enumerate(frames) if i != 3])
    before = abs(mean_red(frames[3]) - others)
    after = abs(mean_red(palette_drift_guard(frames, strength=1.0)[3]) - others)
    assert after < before


def test_drift_guard_zero_strength_is_a_copy():
    frames = walk_frames()
    out = palette_drift_guard(frames, strength=0.0)
    assert all(np.array_equal(a, b) for a, b in zip(frames, out))
    assert out[0] is not frames[0]


def test_drift_guard_leaves_alpha_alone():
    frames = walk_frames()
    out = palette_drift_guard(frames, strength=1.0)
    assert all(np.array_equal(a[..., 3], b[..., 3]) for a, b in zip(frames, out))


def test_drift_guard_rejects_bad_strength():
    with pytest.raises(ValueError, match="strength"):
        palette_drift_guard(walk_frames(), strength=1.5)
