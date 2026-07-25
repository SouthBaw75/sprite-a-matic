"""Stage 6 — lay normalized frames into an atlas and describe it.

Frames within a state are all the same size by the time they get here (stage 5),
so packing is a grid, not a bin-packing problem. That is a feature: a grid is
deterministic, trivially debuggable, and the manifest records absolute rects
anyway so nothing downstream depends on the layout.

Sheets are power-of-2 (512/1024/2048/...) because GPUs sample them more
efficiently and some older pipelines still require it. States are laid out in
sorted name order and always start on a fresh row, so a diff of two manifests
generated a week apart is readable.
"""

from __future__ import annotations

from pathlib import Path
from typing import Mapping, Sequence

import numpy as np

from ..manifest import Frame, Manifest, State

MAX_SHEET = 8192


def _next_power_of_two(n: int) -> int:
    p = 1
    while p < n:
        p *= 2
    return p


def _fps_to_duration_ms(fps: int) -> int:
    if fps <= 0:
        raise ValueError(f"fps must be positive, got {fps}")
    return int(round(1000.0 / fps))


class StateInput:
    """One state ready to pack: its frames, its timing, and its pivots."""

    def __init__(
        self,
        frames: Sequence[np.ndarray],
        pivots: Sequence[tuple[float, float]],
        fps: int = 12,
        loop: bool = True,
    ) -> None:
        if len(frames) != len(pivots):
            raise ValueError(f"{len(frames)} frames but {len(pivots)} pivots")
        if not frames:
            raise ValueError("a state needs at least one frame")
        sizes = {f.shape[:2] for f in frames}
        if len(sizes) != 1:
            raise ValueError(
                f"frames must share one size after normalization, got {sorted(sizes)}"
            )
        self.frames = list(frames)
        self.pivots = list(pivots)
        self.fps = fps
        self.loop = loop

    @property
    def frame_size(self) -> tuple[int, int]:
        """``(width, height)`` of every frame in this state."""
        h, w = self.frames[0].shape[:2]
        return w, h


def pack(
    states: Mapping[str, StateInput],
    asset_id: str,
    pixels_per_unit: int = 64,
    sheet_name: str = "sheet.png",
) -> tuple[np.ndarray, Manifest]:
    """Compose states into one atlas and build its manifest.

    Args:
        states: State name -> :class:`StateInput`.
        asset_id: Identity recorded in the manifest, e.g. ``"cow_hereford"``.
        pixels_per_unit: World scale hint for the engine importer. Getting this
            and the pivot right together is what fixes floating/sinking sprites.
        sheet_name: Filename the manifest will point at.

    Returns:
        ``(sheet_rgba, manifest)``. The sheet is ``(H, W, 4)`` uint8.

    Raises:
        ValueError: If *states* is empty, or the frames cannot fit in a sheet up
            to ``MAX_SHEET`` square.
    """
    if not states:
        raise ValueError("pack needs at least one state")

    ordered = sorted(states.items())
    widest = max(s.frame_size[0] for _, s in ordered)

    # Find the smallest square power-of-2 sheet that fits every state, each
    # starting on its own row. Trying sizes in order keeps this deterministic.
    size = _next_power_of_two(widest)
    while size <= MAX_SHEET:
        layout = _try_layout(ordered, size)
        if layout is not None:
            break
        size *= 2
    else:
        raise ValueError(
            f"frames do not fit in a {MAX_SHEET}x{MAX_SHEET} sheet; "
            "split the asset into multiple sheets or reduce frame size"
        )

    sheet = np.zeros((size, size, 4), dtype=np.uint8)
    manifest = Manifest(
        id=asset_id,
        sheet=sheet_name,
        sheet_size=(size, size),
        pixels_per_unit=pixels_per_unit,
    )

    for name, state_input, placements in layout:
        duration = _fps_to_duration_ms(state_input.fps)
        state = State(fps=state_input.fps, loop=state_input.loop)
        for frame, pivot, (x, y) in zip(state_input.frames, state_input.pivots, placements):
            h, w = frame.shape[:2]
            sheet[y : y + h, x : x + w] = frame
            state.frames.append(
                Frame(rect=(x, y, w, h), pivot=pivot, duration_ms=duration)
            )
        manifest.add_state(name, state)

    return sheet, manifest


def _try_layout(
    ordered: Sequence[tuple[str, StateInput]], size: int
) -> list[tuple[str, StateInput, list[tuple[int, int]]]] | None:
    """Attempt a row-per-state grid layout in a *size* x *size* sheet.

    Returns ``None`` if it does not fit, so the caller can try the next size up.
    """
    result: list[tuple[str, StateInput, list[tuple[int, int]]]] = []
    cursor_y = 0

    for name, state in ordered:
        fw, fh = state.frame_size
        if fw > size:
            return None
        per_row = size // fw
        rows = -(-len(state.frames) // per_row)  # ceil
        if cursor_y + rows * fh > size:
            return None

        placements: list[tuple[int, int]] = []
        for i in range(len(state.frames)):
            col, row = i % per_row, i // per_row
            placements.append((col * fw, cursor_y + row * fh))
        result.append((name, state, placements))
        cursor_y += rows * fh

    return result


def write_sheet(sheet: np.ndarray, out_dir: Path, sheet_name: str = "sheet.png") -> Path:
    """Write the atlas PNG. Always PNG with alpha — never a lossy format."""
    from PIL import Image

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / sheet_name
    Image.fromarray(np.asarray(sheet), mode="RGBA").save(path, format="PNG", optimize=True)
    return path
