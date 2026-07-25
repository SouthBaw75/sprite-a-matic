# sprite-a-matic

Give it a reference image. Get back game-ready animations.

A standalone tool that turns a single reference image into animated sprite
sheets with true alpha, stable anchor points, and a manifest an engine can
import without a human touching a slicing grid.

Inspired by what [Makko.ai](https://www.makko.ai/)'s Art Studio does, built as a
local program: no credit meter, no browser, reruns are free.

> **Status:** early. The deterministic core (§ *What's real* below) works and is
> tested. Model providers are interfaces only — nothing calls a paid API yet.

## Why this exists

The generative step is a commodity API call. The part that makes an AI sprite
actually *usable* is the unglamorous plumbing after it:

- **true alpha** that keeps antialiased fur and thin outlines instead of peeling
  them off with a threshold
- **anchor points** that don't jitter between frames, so characters stop
  floating or sinking in-engine
- **one palette** across a loop, so motion doesn't flicker
- **a manifest** carrying frame rects, per-frame pivots, fps, and loop flags

That plumbing is deterministic: same input, same output, cached by content hash.
It's also where roughly all the quality lives, so it's what this repo is mostly
about. See [`docs/RESEARCH.md`](docs/RESEARCH.md) for the full pipeline spec and
the research behind it, and [`docs/DECISIONS.md`](docs/DECISIONS.md) for settled
choices.

## The pipeline

```
[1] STYLE ANCHOR   reference image(s) -> persisted project style anchors
[2] IDENTITY LOCK  ref -> canonical, style-locked character sheet     <- model
[3] MOTION         sheet + state -> raw frames                        <- model
[4] ALPHA          chroma background -> true alpha, soft unmix, de-fringe
[5] NORMALIZE      trim -> common canvas -> anchor solve -> palette -> deflicker
[6] CULL & PACK    key-pose selection -> atlas -> manifest.json
[7] ENGINE         Unity/Godot importer: slice, pivot, PPU, AnimationClips
```

Stages 4-6 are pure, offline, and unit-tested. Stages 2-3 sit behind a provider
interface so a model deprecation is a one-file change.

## What's real today

| Module | State |
|---|---|
| `core.alpha` — soft-alpha chroma unmix + de-fringe | working, tested |
| `core.normalize` — trim, common canvas, anchor solve, palette lock | working, tested |
| `core.pack` — power-of-2 atlas packing | working, tested |
| `manifest` — manifest emit + Aseprite `json-array` export | working, tested |
| `providers.*` — identity / motion / matting backends | **interfaces only** |
| `cli` — `sprite-a-matic pack` | working for offline stages |
| `exporters.unity` — AssetPostprocessor | not started |

## Quickstart

Needs [uv](https://docs.astral.sh/uv/) and Python 3.11+. No API key, no network.

```bash
uv sync --extra dev
uv run pytest                                        # 48 tests, ~0.2s
uv run python examples/make_demo_frames.py demo/     # stand-in for a model
uv run sprite-a-matic pack demo/walk --state walk_s --fps 12 -o demo/out
```

That writes `demo/out/sheet.png`, `manifest.json`, `sheet.aseprite.json`, and
`provenance.json`.

`examples/make_demo_frames.py` exists because stages 1-3 are not implemented
yet — it produces exactly what a `MotionProvider` is contracted to return
(ordered frames on flat magenta), so the offline half can be run and judged
today. Its shapes are crude on purpose but its *properties* are not: feathered
edges standing in for fur, a torso that must not drift, and feet on a constant
row.

To pack several states into one atlas, use the Python API — the CLI does one
state per invocation:

```python
from spritestudio.core import StateInput, normalize_state, pack, unmix_chroma, write_sheet

states = {}
for name, frames, fps in [("walk_s", walk_rgb, 12), ("idle_s", idle_rgb, 6)]:
    keyed = [unmix_chroma(f[..., :3]) for f in frames]
    norm = normalize_state(keyed, anchor_mode="locked")
    states[name] = StateInput(norm.frames, norm.pivots, fps=fps, loop=True)

sheet, manifest = pack(states, asset_id="cow_hereford", pixels_per_unit=64)
write_sheet(sheet, "out/cow"); manifest.write("out/cow")
```

## Output contract

Every asset is a directory. The manifest is the interface to any engine:

```jsonc
{
  "schemaVersion": 1,
  "id": "cow_hereford",
  "sheet": "sheet.png",
  "sheetSize": [1024, 1024],
  "pixelsPerUnit": 64,
  "states": {
    "walk_s": {
      "fps": 12, "loop": true,
      "frames": [
        { "rect": [0, 0, 128, 128], "pivot": [0.5, 0.08], "durationMs": 83 }
      ]
    }
  }
}
```

Absolute frame rects (survives repacking), per-frame normalized pivots (kills
sub-pixel jitter), timing and loop flags in the data (so importers need no
hand-authoring). An Aseprite `json-array` file ships alongside for tool
compatibility.

## License

Not yet chosen.
