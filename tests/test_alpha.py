"""Stage 4 tests: does the unmix actually recover what was composited?

The round-trip is the real test. Build a known foreground and alpha, composite
it forward onto magenta, then check the unmix gets both back. A threshold-based
implementation fails these on the feathered rim, which is the whole point.
"""

from __future__ import annotations

import numpy as np
import pytest

from spritestudio.core.alpha import MAGENTA, alpha_bbox, unmix_chroma

from .conftest import composite_over, soft_disc


def test_solid_core_fully_opaque(disc_on_magenta):
    image, expected_alpha, _ = disc_on_magenta
    out = unmix_chroma(image)
    core = expected_alpha >= 1.0
    assert core.any()
    assert (out[..., 3][core] == 255).all()


def test_far_background_fully_transparent(disc_on_magenta):
    image, expected_alpha, _ = disc_on_magenta
    out = unmix_chroma(image)
    outside = expected_alpha <= 0.0
    assert (out[..., 3][outside] == 0).all()


def test_feathered_rim_keeps_partial_alpha(disc_on_magenta):
    """The rim must survive as partial coverage, not snap to 0 or 255.

    This is the difference between a sprite with fur and a sprite with a
    hard-edged sticker outline.
    """
    image, expected_alpha, _ = disc_on_magenta
    out = unmix_chroma(image)
    rim = (expected_alpha > 0.15) & (expected_alpha < 0.85)
    assert rim.sum() > 20, "fixture should have a meaningful rim"
    rim_alpha = out[..., 3][rim]
    assert ((rim_alpha > 0) & (rim_alpha < 255)).mean() > 0.8


def test_alpha_round_trip_is_close(disc_on_magenta):
    image, expected_alpha, _ = disc_on_magenta
    out = unmix_chroma(image)
    recovered = out[..., 3].astype(np.float64) / 255.0
    assert np.abs(recovered - expected_alpha).mean() < 0.05


def test_colour_round_trip_on_opaque_pixels(disc_on_magenta):
    """Unmixed colour must match the original where coverage is full."""
    image, expected_alpha, expected_rgb = disc_on_magenta
    out = unmix_chroma(image)
    core = expected_alpha >= 1.0
    diff = np.abs(out[..., :3][core].astype(np.int16) - expected_rgb[core].astype(np.int16))
    assert diff.max() <= 2


def test_no_magenta_fringe_survives(disc_on_magenta):
    """No output pixel may still look like the chroma colour.

    Residual chroma in the boundary band is the single most recognisable artifact
    of a cheap keying pipeline: a magenta halo that only appears once the sprite
    is composited over something else.
    """
    image, _, _ = disc_on_magenta
    out = unmix_chroma(image)
    visible = out[..., 3] > 8
    rgb = out[..., :3][visible].astype(np.int16)
    # Magenta-ness: high red and blue with low green.
    magenta_like = (rgb[:, 0] > 200) & (rgb[:, 1] < 60) & (rgb[:, 2] > 200)
    assert not magenta_like.any()


def test_works_on_a_different_chroma_colour():
    """Nothing in the solve is specific to magenta."""
    green = (0, 255, 0)
    fg, alpha = soft_disc()
    image = composite_over(fg, alpha, green)
    out = unmix_chroma(image, background=green)
    recovered = out[..., 3].astype(np.float64) / 255.0
    assert np.abs(recovered - alpha).mean() < 0.05


def test_transparent_pixels_have_stable_colour(disc_on_magenta):
    """Fully transparent pixels are zeroed so the PNG is byte-reproducible."""
    image, _, _ = disc_on_magenta
    out = unmix_chroma(image)
    fully_clear = out[..., 3] == 0
    assert (out[..., :3][fully_clear] == 0).all()


def test_deterministic(disc_on_magenta):
    image, _, _ = disc_on_magenta
    assert np.array_equal(unmix_chroma(image), unmix_chroma(image))


def test_rejects_bad_shape():
    with pytest.raises(ValueError, match="H, W, 3"):
        unmix_chroma(np.zeros((8, 8), dtype=np.uint8))


def test_rejects_out_of_range_tolerances(disc_on_magenta):
    image, _, _ = disc_on_magenta
    with pytest.raises(ValueError, match="relative coverage"):
        unmix_chroma(image, hi=1.5)
    with pytest.raises(ValueError, match="absolute distance"):
        unmix_chroma(image, lo=1.2)


def test_hi_is_relative_to_the_palette(disc_on_magenta):
    """The regression that made `hi` relative in the first place.

    A foreground colour far from the chroma colour must not be judged more
    opaque than a near one. Two discs with identical coverage but very
    different palettes must recover near-identical alpha.
    """
    _, expected_alpha, _ = disc_on_magenta
    fg_far, alpha = soft_disc()
    fg_near = np.zeros_like(fg_far)
    fg_near[..., 0] = 210  # muted mauve: much closer to magenta
    fg_near[..., 1] = 120
    fg_near[..., 2] = 200

    far = unmix_chroma(composite_over(fg_far, alpha, MAGENTA))[..., 3] / 255.0
    near = unmix_chroma(composite_over(fg_near, alpha, MAGENTA))[..., 3] / 255.0

    rim = (expected_alpha > 0.15) & (expected_alpha < 0.85)
    assert np.abs(far[rim] - near[rim]).mean() < 0.12


def test_all_background_yields_empty_sprite():
    """A frame the model rendered as pure background must come back empty.

    It must not raise here — stage 5 is where a blank frame is reported as a
    generation failure, and it needs an unambiguous input to detect.
    """
    image = np.zeros((16, 16, 3), dtype=np.uint8)
    image[..., 0] = MAGENTA[0]
    image[..., 2] = MAGENTA[2]
    out = unmix_chroma(image)
    assert (out[..., 3] == 0).all()
    assert alpha_bbox(out) is None


def test_alpha_bbox_is_tight():
    rgba = np.zeros((20, 20, 4), dtype=np.uint8)
    rgba[5:12, 3:9, 3] = 255
    assert alpha_bbox(rgba) == (3, 5, 6, 7)
