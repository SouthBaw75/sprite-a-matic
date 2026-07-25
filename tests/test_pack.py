"""Stage 6 + manifest tests: is the sheet correct and is the contract honest?

The important guarantee: the pixels a manifest rect points at must be the frame
that rect claims. If that ever drifts, every downstream engine silently shows the
wrong art, so it is asserted directly rather than inferred from sheet size.
"""

from __future__ import annotations

import json

import numpy as np
import pytest

from spritestudio.core.normalize import normalize_state
from spritestudio.core.pack import StateInput, pack, write_sheet
from spritestudio.manifest import SCHEMA_VERSION, Manifest

from .conftest import walk_frames


def _state(count: int = 6, fps: int = 12, loop: bool = True) -> StateInput:
    normalized = normalize_state(walk_frames(count))
    return StateInput(normalized.frames, normalized.pivots, fps=fps, loop=loop)


def test_sheet_is_square_power_of_two():
    sheet, manifest = pack({"walk_s": _state()}, asset_id="cow")
    w, h = manifest.sheet_size
    assert w == h
    assert w & (w - 1) == 0
    assert sheet.shape == (h, w, 4)


def test_every_rect_points_at_its_own_frame():
    """The core correctness guarantee of the packer."""
    state = _state()
    sheet, manifest = pack({"walk_s": state}, asset_id="cow")
    for frame, entry in zip(state.frames, manifest.states["walk_s"].frames):
        x, y, w, h = entry.rect
        assert np.array_equal(sheet[y : y + h, x : x + w], frame)


def test_frames_do_not_overlap():
    sheet, manifest = pack({"walk_s": _state(), "idle_s": _state(3)}, asset_id="cow")
    occupancy = np.zeros(manifest.sheet_size[::-1], dtype=np.int16)
    for state in manifest.states.values():
        for frame in state.frames:
            x, y, w, h = frame.rect
            occupancy[y : y + h, x : x + w] += 1
    assert occupancy.max() <= 1


def test_rects_stay_inside_the_sheet():
    _, manifest = pack({"walk_s": _state(), "attack_e": _state(9)}, asset_id="cow")
    sw, sh = manifest.sheet_size
    for state in manifest.states.values():
        for x, y, w, h in (f.rect for f in state.frames):
            assert 0 <= x and x + w <= sw
            assert 0 <= y and y + h <= sh


def test_multiple_states_all_present():
    _, manifest = pack(
        {"walk_s": _state(6), "idle_s": _state(2), "run_s": _state(8)}, asset_id="cow"
    )
    assert set(manifest.states) == {"walk_s", "idle_s", "run_s"}
    assert manifest.frame_count == 16


def test_duration_comes_from_fps():
    _, manifest = pack({"walk_s": _state(fps=12)}, asset_id="cow")
    assert manifest.states["walk_s"].frames[0].duration_ms == 83
    _, manifest = pack({"walk_s": _state(fps=25)}, asset_id="cow")
    assert manifest.states["walk_s"].frames[0].duration_ms == 40


def test_loop_flag_is_carried():
    _, manifest = pack({"attack_e": _state(loop=False)}, asset_id="cow")
    assert manifest.states["attack_e"].loop is False


def test_deterministic():
    a_sheet, a_manifest = pack({"walk_s": _state()}, asset_id="cow")
    b_sheet, b_manifest = pack({"walk_s": _state()}, asset_id="cow")
    assert np.array_equal(a_sheet, b_sheet)
    assert a_manifest.to_dict() == b_manifest.to_dict()


def test_empty_states_rejected():
    with pytest.raises(ValueError, match="at least one state"):
        pack({}, asset_id="cow")


def test_mismatched_frame_sizes_rejected():
    """Frames must already be normalized; a size mismatch is a caller bug."""
    with pytest.raises(ValueError, match="share one size"):
        StateInput(
            [np.zeros((8, 8, 4), np.uint8), np.zeros((9, 9, 4), np.uint8)],
            [(0.5, 0.0), (0.5, 0.0)],
        )


def test_pivot_count_must_match_frames():
    with pytest.raises(ValueError, match="frames but"):
        StateInput([np.zeros((8, 8, 4), np.uint8)], [])


def test_oversized_frames_rejected():
    huge = [np.zeros((9000, 9000, 4), dtype=np.uint8)]
    with pytest.raises(ValueError, match="do not fit"):
        pack({"walk_s": StateInput(huge, [(0.5, 0.0)])}, asset_id="cow")


# --- manifest contract ---------------------------------------------------------


def test_manifest_records_both_coordinate_origins():
    """Self-describing, so an importer never has to guess which way y runs."""
    _, manifest = pack({"walk_s": _state()}, asset_id="cow")
    data = manifest.to_dict()
    assert data["rectOrigin"] == "top-left"
    assert data["pivotOrigin"] == "bottom-left"
    assert data["schemaVersion"] == SCHEMA_VERSION


def test_manifest_round_trips(tmp_path):
    _, manifest = pack({"walk_s": _state(), "idle_s": _state(2)}, asset_id="cow")
    manifest.write(tmp_path)
    assert Manifest.read(tmp_path / "manifest.json").to_dict() == manifest.to_dict()


def test_manifest_rejects_a_future_schema():
    with pytest.raises(ValueError, match="unsupported manifest schemaVersion"):
        Manifest.from_dict({"schemaVersion": 999, "id": "x", "sheet": "s.png", "sheetSize": [8, 8]})


def test_aseprite_export_tags_each_state(tmp_path):
    _, manifest = pack({"walk_s": _state(6), "idle_s": _state(2)}, asset_id="cow")
    manifest.write(tmp_path)
    data = json.loads((tmp_path / "sheet.aseprite.json").read_text())

    assert len(data["frames"]) == 8
    tags = {t["name"]: (t["from"], t["to"]) for t in data["meta"]["frameTags"]}
    assert tags["idle_s"] == (0, 1)  # states are emitted in sorted order
    assert tags["walk_s"] == (2, 7)
    covered = sorted(i for t in tags.values() for i in range(t[0], t[1] + 1))
    assert covered == list(range(8))


def test_write_sheet_produces_a_loadable_rgba_png(tmp_path):
    from PIL import Image

    sheet, manifest = pack({"walk_s": _state()}, asset_id="cow")
    path = write_sheet(sheet, tmp_path)
    with Image.open(path) as img:
        assert img.mode == "RGBA"
        assert img.size == manifest.sheet_size
        assert np.array_equal(np.asarray(img), sheet)
