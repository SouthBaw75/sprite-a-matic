"""Synthetic fixtures — the whole deterministic core is testable with no model."""

from __future__ import annotations

import numpy as np
import pytest

from spritestudio.core.alpha import MAGENTA


def composite_over(
    fg: np.ndarray, alpha: np.ndarray, background: tuple[int, int, int]
) -> np.ndarray:
    """Composite straight-alpha *fg* over a solid colour, the forward direction.

    Tests use this to build inputs whose correct answer is known exactly: run it
    forward to make a chroma-background image, then check that ``unmix_chroma``
    recovers the alpha and colour it started from.
    """
    b = np.asarray(background, dtype=np.float64)
    a = alpha[..., None]
    return np.rint(a * fg.astype(np.float64) + (1.0 - a) * b).astype(np.uint8)


def soft_disc(
    size: int = 64, radius: float = 20.0, feather: float = 3.0
) -> tuple[np.ndarray, np.ndarray]:
    """A feathered disc: solid core, antialiased rim, transparent outside.

    The feathered rim is the point. A hard-edged shape would pass a naive
    threshold implementation, so it would not test anything that matters.
    """
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float64)
    centre = (size - 1) / 2.0
    dist = np.hypot(yy - centre, xx - centre)
    alpha = np.clip((radius - dist) / feather, 0.0, 1.0)

    fg = np.zeros((size, size, 3), dtype=np.uint8)
    fg[..., 0] = 200  # a warm ochre, nothing like magenta
    fg[..., 1] = 150
    fg[..., 2] = 90
    return fg, alpha


@pytest.fixture
def disc_on_magenta() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """``(chroma_image, expected_alpha, expected_rgb)`` for a feathered disc."""
    fg, alpha = soft_disc()
    return composite_over(fg, alpha, MAGENTA), alpha, fg


def walk_frames(count: int = 6, size: int = 48) -> list[np.ndarray]:
    """A crude walk cycle: a body whose feet stay put while a leg swings.

    Deliberately built so the bounding box changes shape frame to frame — that is
    what makes bbox-centre alignment visibly wrong and anchor alignment right.
    """
    frames: list[np.ndarray] = []
    for i in range(count):
        rgba = np.zeros((size, size, 4), dtype=np.uint8)
        # Body: fixed position, so any drift in the output is the pipeline's fault.
        rgba[10:34, 18:30, :3] = (180, 120, 80)
        rgba[10:34, 18:30, 3] = 255
        # Leg: swings horizontally, always reaching the same ground row.
        swing = int(round(6 * np.sin(2 * np.pi * i / count)))
        x0 = 22 + swing
        rgba[34:40, x0 : x0 + 4, :3] = (140, 90, 60)
        rgba[34:40, x0 : x0 + 4, 3] = 255
        frames.append(rgba)
    return frames
