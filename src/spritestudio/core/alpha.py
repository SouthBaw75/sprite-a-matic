"""Stage 4 — turn a flat chroma background into true alpha.

Why chroma at all: asking an image model for transparency is unreliable, but
asking it to paint on flat magenta is not. Magenta ``#FF00FF`` is the default
because it effectively never occurs in natural or painted art, so a
colour-distance test separates figure from ground cleanly.

Why *soft* alpha: a hard distance threshold is the difference between a sprite
that looks bought and one that looks generated. Fur, whiskers, and thin outlines
are partial-coverage pixels — a threshold either keeps them as chroma-tinted
fringe or peels them off entirely. Both read as cheap. Instead we solve the
compositing equation per boundary pixel.

The model is the standard compositing equation over a known background ``B``::

    C = a * F + (1 - a) * B

That is underdetermined for one observation of one pixel (two unknowns, ``a``
and ``F``). We close it by estimating ``F`` from nearby confidently-opaque
pixels, then solving for ``a`` by projection onto the ``B``->``F`` line::

    C - F = (1 - a)(B - F)
    (1 - a) = dot(C - F, B - F) / |B - F|^2

and recovering the unmixed colour as ``F = (C - (1 - a) B) / a``.

Everything here is pure and deterministic: same pixels in, same pixels out. No
network, no model, no randomness (see ``D3``).

Note on ``D2``: with a hand-drawn/painted target, this stage is load-bearing —
painted fur has no hard edge anywhere, so almost the entire silhouette is a
partial-coverage boundary rather than a thin ring around a crisp shape.
"""

from __future__ import annotations

import numpy as np

MAGENTA = (255, 0, 255)

# Absolute normalized RGB distance at or below which a pixel is certainly
# background. Absolute is right here: being *at* the chroma colour genuinely means
# background, whatever the artwork looks like.
DEFAULT_LO = 0.06

# Coverage at or above which a pixel is certainly foreground, as a fraction of
# this frame's own fully-opaque distance from the chroma colour.
#
# This has to be relative. A pixel's distance from magenta scales with how
# different the artwork's colour is from magenta, so any absolute threshold
# silently means "different opacity for a blue cow than a pink one" — and forces
# half-covered fur to fully opaque whenever the palette happens to contrast
# strongly. Normalizing by the frame's own reference distance removes the
# dependence on palette entirely.
DEFAULT_HI = 0.9

# Quantile of the distance field taken as "fully opaque". A high quantile rather
# than the max, so one stray saturated pixel cannot rescale the whole frame.
_OPAQUE_QUANTILE = 0.98

# Below this reference distance the frame contains nothing that differs from the
# background meaningfully, and is treated as empty.
_MIN_REFERENCE_DISTANCE = 1e-3

# Alpha at which the unmixed colour is trusted completely by the de-fringe blend.
# Kept low deliberately: only genuinely faint pixels have unstable colour.
_DEFRINGE_FULL_TRUST_ALPHA = 0.25

# How far to grow the confident-foreground colour estimate into the boundary
# band. 6 iterations of a 3x3 mean reaches ~6px, comfortably wider than any
# antialiased edge we expect.
_FG_ESTIMATE_ITERATIONS = 6


def _box_mean_3x3(values: np.ndarray, weights: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """One iteration of a weighted 3x3 mean, edge-padded.

    Returns the accumulated (value, weight) sums rather than the quotient so the
    caller can keep iterating without dividing by zero in unreached regions.
    """
    pad_v = np.pad(values, ((1, 1), (1, 1), (0, 0)), mode="edge")
    pad_w = np.pad(weights, ((1, 1), (1, 1)), mode="edge")

    v_sum = np.zeros_like(values)
    w_sum = np.zeros_like(weights)
    for dy in (0, 1, 2):
        for dx in (0, 1, 2):
            h, w = weights.shape
            v_sum += pad_v[dy : dy + h, dx : dx + w, :]
            w_sum += pad_w[dy : dy + h, dx : dx + w]
    return v_sum, w_sum


def _estimate_foreground(
    rgb: np.ndarray, confident_fg: np.ndarray, iterations: int
) -> np.ndarray:
    """Propagate confidently-opaque colours outward into the boundary band.

    A boundary pixel's true colour is, to a good approximation, the colour of the
    opaque material just inside it. Repeated weighted means grow that estimate
    outward without ever letting background colour vote.
    """
    values = rgb * confident_fg[..., None]
    weights = confident_fg.astype(np.float64)

    for _ in range(iterations):
        v_sum, w_sum = _box_mean_3x3(values, weights)
        reached = w_sum > 0
        values = np.where(reached[..., None], v_sum / np.maximum(w_sum[..., None], 1e-12), 0.0)
        weights = reached.astype(np.float64)

    # Anywhere the estimate never reached (a frame with no opaque pixels at all)
    # falls back to mid-grey, which keeps the projection below well-defined.
    unreached = weights <= 0
    values[unreached] = 0.5
    return values


def unmix_chroma(
    rgb: np.ndarray,
    background: tuple[int, int, int] = MAGENTA,
    lo: float = DEFAULT_LO,
    hi: float = DEFAULT_HI,
    defringe: bool = True,
) -> np.ndarray:
    """Recover straight (un-premultiplied) RGBA from a chroma-background image.

    Args:
        rgb: ``(H, W, 3)`` uint8 or float array. Floats are assumed 0..255.
        background: The chroma colour the frame was generated on.
        lo: Absolute normalized distance at or below which a pixel is forced
            fully transparent.
        hi: Relative coverage (0..1, as a fraction of this frame's own opaque
            reference distance) at or above which a pixel is forced fully opaque.
        defringe: Replace the colour of near-transparent pixels with the
            estimated foreground colour. Without this, pixels whose alpha is
            close to zero keep a numerically unstable unmixed colour that shows
            up as a coloured halo the moment the sprite is composited over a
            background that is not the chroma one.

    Returns:
        ``(H, W, 4)`` uint8 straight-alpha RGBA.

    Raises:
        ValueError: If *rgb* is not an ``(H, W, 3)`` array or ``lo >= hi``.
    """
    arr = np.asarray(rgb)
    if arr.ndim != 3 or arr.shape[2] != 3:
        raise ValueError(f"expected an (H, W, 3) RGB array, got shape {arr.shape}")
    if not 0.0 < hi <= 1.0:
        raise ValueError(f"hi is a relative coverage in 0..1, got {hi}")
    if not 0.0 <= lo < 1.0:
        raise ValueError(f"lo is an absolute distance in 0..1, got {lo}")

    c = arr.astype(np.float64) / 255.0
    b = np.asarray(background, dtype=np.float64) / 255.0

    # sqrt(3) is the largest possible RGB distance, so this is scale-free.
    dist = np.linalg.norm(c - b, axis=2) / np.sqrt(3.0)

    # What "fully opaque" looks like *for this frame*, so thresholds do not
    # depend on the artwork's palette. See DEFAULT_HI.
    reference = float(np.quantile(dist, _OPAQUE_QUANTILE))
    if reference < _MIN_REFERENCE_DISTANCE:
        # Nothing here differs from the background: the frame is empty. Callers
        # detect this via alpha_bbox() and report it as a generation failure.
        return np.zeros((*dist.shape, 4), dtype=np.uint8)

    coverage = np.clip(dist / reference, 0.0, 1.0)
    confident_bg = dist <= lo
    confident_fg = coverage >= hi

    f_est = _estimate_foreground(c, confident_fg, _FG_ESTIMATE_ITERATIONS)

    # Solve (1 - a) = dot(C - F, B - F) / |B - F|^2 over the boundary band.
    bf = b - f_est
    denom = np.einsum("ijk,ijk->ij", bf, bf)
    numer = np.einsum("ijk,ijk->ij", c - f_est, bf)

    # Where the estimated foreground colour is itself ~the background colour the
    # projection is degenerate (the character really is magenta there). Fall back
    # to a linear ramp across the band, which is the honest answer given we
    # cannot distinguish coverage from colour in that case.
    degenerate = denom < 1e-6
    with np.errstate(divide="ignore", invalid="ignore"):
        alpha = 1.0 - np.where(degenerate, np.nan, numer / np.maximum(denom, 1e-12))
    ramp = np.clip(coverage / hi, 0.0, 1.0)
    alpha = np.where(degenerate, ramp, alpha)
    alpha = np.clip(np.nan_to_num(alpha, nan=0.0), 0.0, 1.0)

    # The confident regions are not opinions; overwrite whatever the solve said.
    alpha[confident_bg] = 0.0
    alpha[confident_fg] = 1.0

    # Unmix: F = (C - (1 - a) B) / a. Guarded, then clamped back into gamut.
    safe_a = np.maximum(alpha, 1e-4)[..., None]
    f_true = (c - (1.0 - alpha)[..., None] * b) / safe_a
    f_true = np.clip(f_true, 0.0, 1.0)

    if defringe:
        # Blend toward the neighbourhood estimate as alpha falls, so unstable
        # low-coverage colour never survives into the output. Only the genuinely
        # faint pixels are affected — the unmix is trustworthy well before full
        # coverage, and blending mid-alpha pixels would flatten painted detail.
        trust = np.clip(alpha / _DEFRINGE_FULL_TRUST_ALPHA, 0.0, 1.0)[..., None]
        f_true = trust * f_true + (1.0 - trust) * f_est
        f_true = np.clip(f_true, 0.0, 1.0)

    # Fully transparent pixels get a defined colour so the PNG is byte-stable.
    f_true[alpha <= 0.0] = 0.0

    out = np.empty((*alpha.shape, 4), dtype=np.uint8)
    out[..., :3] = np.rint(f_true * 255.0).astype(np.uint8)
    out[..., 3] = np.rint(alpha * 255.0).astype(np.uint8)
    return out


def alpha_bbox(rgba: np.ndarray, threshold: int = 0) -> tuple[int, int, int, int] | None:
    """Tight ``(x, y, w, h)`` bounding box of pixels with alpha > *threshold*.

    Returns ``None`` for a fully transparent frame, which callers must handle —
    a blank frame is a generation failure worth surfacing, not padding silently.
    """
    alpha = np.asarray(rgba)[..., 3]
    rows = np.flatnonzero(alpha.max(axis=1) > threshold)
    cols = np.flatnonzero(alpha.max(axis=0) > threshold)
    if rows.size == 0 or cols.size == 0:
        return None
    y0, y1 = int(rows[0]), int(rows[-1])
    x0, x1 = int(cols[0]), int(cols[-1])
    return x0, y0, x1 - x0 + 1, y1 - y0 + 1
