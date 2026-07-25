"""Stage 5 — make a pile of frames behave like an animation.

Three problems, in the order they must be solved:

1. **Frames disagree on size.** Trim each to its alpha bounding box, then re-place
   them on one canvas shared by the whole state.
2. **Frames disagree on where the character *is*.** This is the one that matters.
   Aligning trimmed frames by their bounding-box centre looks obviously correct
   and is wrong: when a leg extends, the bbox grows, the centre moves, and the
   character slides or bobs by a pixel or two every frame. Align by the
   **ground-contact anchor** instead, and the feet stay put.
3. **Colours drift between frames.** Independent generations of "the same" cow
   are never quite the same colour, which reads as flicker in motion.

The anchor is also what stops a sprite floating or sinking in-engine: the pivot
we hand the importer *is* the ground-contact point, so placing a sprite at a
world position puts its feet there.

Pure and deterministic (``D3``). Frames are ``(H, W, 4)`` straight-alpha uint8.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Sequence

import numpy as np

from .alpha import alpha_bbox

AnchorMode = Literal["locked", "per_frame"]

# Rows above the lowest opaque row that still count as "touching the ground".
# A few rows of tolerance keeps a single stray antialiased pixel from yanking the
# anchor sideways, without blurring a genuine step.
_CONTACT_BAND = 3

# Alpha below this does not count as ground contact — it is fur haze, not a foot.
_CONTACT_ALPHA = 40


@dataclass(frozen=True)
class NormalizedState:
    """A state's frames, all the same size and all anchored consistently."""

    frames: list[np.ndarray]
    canvas_size: tuple[int, int]
    pivots: list[tuple[float, float]]

    def __post_init__(self) -> None:
        if len(self.frames) != len(self.pivots):
            raise ValueError(
                f"{len(self.frames)} frames but {len(self.pivots)} pivots"
            )


def ground_contact(rgba: np.ndarray) -> tuple[float, float] | None:
    """Find the ``(x, y)`` pixel where this sprite meets the ground.

    ``y`` is the lowest opaque row (image coordinates, so numerically largest).
    ``x`` is the alpha-weighted centroid of the opaque pixels within
    ``_CONTACT_BAND`` rows of it — weighted, so a foot that is half-covered
    contributes half as much as a solid one.

    Returns ``None`` if nothing in the frame is opaque enough to count.
    """
    alpha = np.asarray(rgba)[..., 3]
    solid_rows = np.flatnonzero((alpha >= _CONTACT_ALPHA).any(axis=1))
    if solid_rows.size == 0:
        return None

    bottom = int(solid_rows[-1])
    top = max(0, bottom - _CONTACT_BAND + 1)
    band = alpha[top : bottom + 1, :].astype(np.float64)
    band[band < _CONTACT_ALPHA] = 0.0

    column_weight = band.sum(axis=0)
    total = column_weight.sum()
    if total <= 0:
        return None

    x = float((column_weight * np.arange(band.shape[1])).sum() / total)
    return x, float(bottom)


def normalize_state(
    frames: Sequence[np.ndarray],
    anchor_mode: AnchorMode = "locked",
    padding: int = 2,
) -> NormalizedState:
    """Trim, anchor-align, and re-canvas every frame of one state.

    Args:
        frames: Straight-alpha RGBA frames, in playback order.
        anchor_mode: ``"locked"`` pins every frame to the median contact point,
            which is right for cyclic states — a walk cycle should not translate
            the sprite, the engine moves the character. ``"per_frame"`` keeps
            each frame's own contact point, for states that genuinely displace
            (a lunge, a hop).
        padding: Transparent pixels kept around the content on the shared canvas.

    Returns:
        A :class:`NormalizedState` whose frames all share one size, with pivots
        expressed bottom-left-origin normalized, ready for the manifest.

    Raises:
        ValueError: If *frames* is empty, or if any frame is fully transparent —
            a blank frame means generation failed and is worth failing loudly for.
    """
    if not frames:
        raise ValueError("normalize_state needs at least one frame")

    trimmed: list[np.ndarray] = []
    anchors: list[tuple[float, float]] = []

    for i, frame in enumerate(frames):
        box = alpha_bbox(frame)
        if box is None:
            raise ValueError(f"frame {i} is fully transparent — generation likely failed")
        x, y, w, h = box
        crop = np.asarray(frame)[y : y + h, x : x + w]

        contact = ground_contact(crop)
        if contact is None:
            # Opaque enough to have a bbox but not to have a foot: fall back to
            # bottom-centre of the crop, which is the best available guess.
            contact = ((w - 1) / 2.0, float(h - 1))
        trimmed.append(crop)
        anchors.append(contact)

    if anchor_mode == "locked":
        # Median, not mean: one bad frame should not drag the whole cycle.
        # Only x is locked. Each frame keeps its own contact row, because after
        # trimming that is the bottom of the crop by construction — locking it
        # would say nothing, while locking x is exactly what stops the sideways
        # wander when a limb changes the silhouette.
        locked_x = float(np.median([a[0] for a in anchors]))
        anchors = [(locked_x, a[1]) for a in anchors]

    # The shared canvas must hold every frame when all are aligned on the anchor:
    # size it from the worst-case extent on each side of the anchor point.
    left = max(a[0] for a in anchors)
    right = max(crop.shape[1] - 1 - a[0] for crop, a in zip(trimmed, anchors))
    up = max(a[1] for a in anchors)
    down = max(crop.shape[0] - 1 - a[1] for crop, a in zip(trimmed, anchors))

    canvas_w = int(np.ceil(left + right + 1)) + padding * 2
    canvas_h = int(np.ceil(up + down + 1)) + padding * 2
    anchor_x = int(round(left)) + padding
    anchor_y = int(round(up)) + padding

    placed: list[np.ndarray] = []
    pivots: list[tuple[float, float]] = []
    for crop, (ax, ay) in zip(trimmed, anchors):
        canvas = np.zeros((canvas_h, canvas_w, 4), dtype=np.uint8)
        # Integer placement only: sub-pixel resampling would soften a painted
        # edge on every single frame, and the error is bounded by half a pixel.
        ox = anchor_x - int(round(ax))
        oy = anchor_y - int(round(ay))
        h, w = crop.shape[:2]
        canvas[oy : oy + h, ox : ox + w] = crop
        placed.append(canvas)

        # Manifest pivots are bottom-left origin, normalized (see manifest.py).
        pivots.append(
            (anchor_x / canvas_w, (canvas_h - 1 - anchor_y) / canvas_h)
        )

    return NormalizedState(frames=placed, canvas_size=(canvas_w, canvas_h), pivots=pivots)


def palette_drift_guard(
    frames: Sequence[np.ndarray], strength: float = 0.5
) -> list[np.ndarray]:
    """Pull each frame's colour statistics toward the state's average.

    Under ``D2`` (painted, not pixel art) we deliberately do *not* hard-quantize
    to a fixed palette — that would flatten the gradients the style depends on.
    What actually needs fixing is slow drift: frame 5 being a little warmer than
    frame 4 across the whole sprite, which the eye reads as flicker.

    So this corrects per-channel mean and spread of the *opaque* pixels toward
    the state mean, leaving local detail untouched.

    Args:
        frames: Straight-alpha RGBA frames.
        strength: 0 disables, 1 fully matches every frame to the state average.

    Returns:
        New frames; inputs are not modified.
    """
    if not frames:
        return []
    if not 0.0 <= strength <= 1.0:
        raise ValueError(f"strength must be in 0..1, got {strength}")
    if strength == 0.0:
        return [np.array(f, copy=True) for f in frames]

    stats: list[tuple[np.ndarray, np.ndarray, np.ndarray] | None] = []
    for frame in frames:
        arr = np.asarray(frame)
        mask = arr[..., 3] > 0
        if not mask.any():
            stats.append(None)
            continue
        opaque = arr[..., :3][mask].astype(np.float64)
        stats.append((mask, opaque.mean(axis=0), opaque.std(axis=0)))

    present = [s for s in stats if s is not None]
    if not present:
        return [np.array(f, copy=True) for f in frames]

    target_mean = np.mean([s[1] for s in present], axis=0)
    target_std = np.mean([s[2] for s in present], axis=0)

    out: list[np.ndarray] = []
    for frame, stat in zip(frames, stats):
        arr = np.array(frame, copy=True)
        if stat is None:
            out.append(arr)
            continue
        mask, mean, std = stat
        scale = np.where(std > 1e-6, target_std / np.maximum(std, 1e-6), 1.0)
        pixels = arr[..., :3][mask].astype(np.float64)
        corrected = (pixels - mean) * scale + target_mean
        blended = (1.0 - strength) * pixels + strength * corrected
        arr[..., :3][mask] = np.rint(np.clip(blended, 0, 255)).astype(np.uint8)
        out.append(arr)
    return out
