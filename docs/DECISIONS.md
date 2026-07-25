# Decisions Log

Settled choices. Do not relitigate without a new entry that supersedes an old one.

| # | Date | Decision | Rationale |
|---|------|----------|-----------|
| D1 | 2026-07-25 | **The tool is standalone in this repo**, not a subdirectory of the game repo. The game repo consumes it via generated asset directories plus a dropped-in Unity importer. | It is a general-purpose asset tool, not game logic. Keeps the game repo's sim/presentation split clean and lets the tool be reused or released. Product owner approved. |
| D2 | 2026-07-25 | **Target art style is hand-drawn / painted 2.5D**, not true pixel art. | Matches the game's established look. Drives: Nano Banana 2 / FLUX.2 over Retro Diffusion; high-res canvases; soft-alpha matting is load-bearing (fur has no hard edge); palette handling is a drift *guard*, not hard quantization, so gradients survive. Product owner approved. |
| D3 | 2026-07-25 | **`core` never touches the network.** All model and matting backends live behind `providers/` interfaces; `core` is pure, deterministic, and unit-tested against synthetic fixtures. | Post-processing is where the quality lives and it must be verifiable offline with zero API spend. Also makes model deprecation (see: Sora 2's API ending 2026-09-24) a one-file change. |
| D4 | 2026-07-25 | **Python for `core` + `providers`; C# only for the Unity importer.** | The matting / interpolation / quantization ecosystem is Python-first (NumPy, Pillow, OpenCV, onnxruntime, rembg), and providers ship Python SDKs first. This tool is not part of the game's deterministic sim, so it inherits no `netstandard2.1` constraint. |
| D5 | 2026-07-25 | **Chroma-background generation + soft-alpha unmix is the primary alpha path**, with learned matting (BiRefNet variants) as the fallback for non-chroma inputs. | More reliable than asking a model for transparency. Unmix preserves antialiased fur and thin outlines that a hard threshold destroys — the #1 visible tell of a cheap pipeline. Avoids BRIA RMBG-2.0, whose weights need a paid commercial license. |
| D6 | 2026-07-25 | **Absolute frame rects and per-frame normalized pivots in the manifest**, not grid cell indices. Timing and loop flags live in the data. | Survives repacking; per-frame pivots are what eliminate sub-pixel jitter; data-carried fps/loop means engine importers need no hand-authoring. |

## Open questions (raise before they block)

- **Multi-directional consistency.** A cow from 8 isometric angles, still the
  same cow, is where diffusion is weakest and the isometric camera is most
  demanding. Must be tested at M0 before committing to the AI path over the
  3D-to-2D renderer. See `RESEARCH.md` §9.1.
- **Motion strategy** (grid image vs image-to-video vs pose-conditioned) is
  deliberately deferred — all three sit behind the same `MotionProvider`
  interface, and the deterministic stages are shared by all of them, so the
  decision can wait for real output to compare. See `RESEARCH.md` §3.
- **License** for this repo not yet chosen.
- **Per-asset commercial-rights posture** depends on which provider generated
  it; `provenance.json` exists so this is auditable rather than a guess.
