"""Generate synthetic chroma-background frames, standing in for a model.

Stages 1-3 (the model calls) are not implemented yet, so this produces what a
:class:`~spritestudio.providers.base.MotionProvider` is contracted to return: an
ordered list of frames painted on flat magenta. It lets the whole offline
pipeline be run, tested, and eyeballed with no API key and no network.

The shapes are deliberately crude but the *properties* are the ones that matter:

- **Soft edges.** The body has a feathered rim, standing in for fur. A keying
  implementation that thresholds instead of unmixing will visibly wreck it.
- **A fixed torso and swinging legs.** So drift is measurable — the body must not
  move a pixel between frames, no matter what the legs do to the bounding box.
- **Feet on a constant row.** So the ground-contact anchor has a right answer.

Usage::

    uv run python examples/make_demo_frames.py demo/
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
from PIL import Image

from spritestudio.core.alpha import MAGENTA

CANVAS = 96
BODY_RGB = (168, 116, 72)


def render_state(kind: str, frame_count: int) -> list[Image.Image]:
    """Render one animation state as chroma-background RGB frames."""
    frames: list[Image.Image] = []
    for i in range(frame_count):
        phase = 2.0 * np.pi * i / frame_count
        yy, xx = np.mgrid[0:CANVAS, 0:CANVAS].astype(np.float64)

        # Idle breathes; walking holds the body steady so drift is measurable.
        bob = 1.5 * np.sin(phase) if kind == "idle" else 0.0

        coverage = np.zeros((CANVAS, CANVAS), dtype=np.float64)
        # Body and head: feathered rims, the part that needs a real unmix.
        coverage = np.maximum(
            coverage,
            np.clip((17.0 - np.hypot((yy - 38 - bob) * 1.15, (xx - 48) * 0.75)) / 2.5, 0, 1),
        )
        coverage = np.maximum(
            coverage, np.clip((8.0 - np.hypot(yy - 30 - bob, xx - 66)) / 2.0, 0, 1)
        )
        # Legs: hard-edged, swinging in antiphase, always reaching the same row.
        for leg, base_x in enumerate((40, 56)):
            swing = round(7 * np.sin(phase + leg * np.pi)) if kind == "walk" else 0
            leg_mask = (yy > 50) & (yy < 70) & (np.abs(xx - (base_x + swing)) < 3.5)
            coverage = np.maximum(coverage, leg_mask.astype(np.float64))

        foreground = np.zeros((CANVAS, CANVAS, 3), dtype=np.float64)
        foreground[:] = BODY_RGB
        background = np.zeros((CANVAS, CANVAS, 3), dtype=np.float64)
        background[:] = MAGENTA

        alpha = coverage[..., None]
        composited = alpha * foreground + (1.0 - alpha) * background
        frames.append(Image.fromarray(composited.round().astype(np.uint8)))
    return frames


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path, help="directory to write state subdirectories into")
    parser.add_argument("--walk-frames", type=int, default=8)
    parser.add_argument("--idle-frames", type=int, default=4)
    args = parser.parse_args(argv)

    for kind, count in (("walk", args.walk_frames), ("idle", args.idle_frames)):
        directory = args.out / kind
        directory.mkdir(parents=True, exist_ok=True)
        # Zero-padded, because the pipeline loads frames in sorted filename order.
        for i, image in enumerate(render_state(kind, count)):
            image.save(directory / f"f{i:03d}.png")
        print(f"wrote {count} frames to {directory}")

    print(f"\nNow run:\n  uv run sprite-a-matic pack {args.out / 'walk'} "
          f"--state walk_s --fps 12 -o {args.out / 'out'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
