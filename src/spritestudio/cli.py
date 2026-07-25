"""Command line entry point.

Only the offline stages are wired up so far, which is deliberate: the whole
deterministic pipeline can be exercised end to end with no API key and no
network. ``animate`` (stages 1-3) arrives with the first provider.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

from . import PIPELINE_VERSION
from .core.alpha import MAGENTA, unmix_chroma
from .core.normalize import normalize_state, palette_drift_guard
from .core.pack import StateInput, pack, write_sheet


def _load_frames(directory: Path) -> tuple[list[np.ndarray], list[str]]:
    """Load frames in sorted filename order.

    Sorted, not directory order, because frame order is animation order and it
    must not depend on the filesystem. Zero-pad your filenames.
    """
    from PIL import Image

    paths = sorted(
        p for p in directory.iterdir() if p.suffix.lower() in {".png", ".webp"}
    )
    if not paths:
        raise SystemExit(f"no .png or .webp frames found in {directory}")
    return [np.asarray(Image.open(p).convert("RGBA")) for p in paths], [p.name for p in paths]


def _parse_hex_color(value: str) -> tuple[int, int, int]:
    text = value.lstrip("#")
    if len(text) != 6:
        raise argparse.ArgumentTypeError(f"expected a 6-digit hex colour, got {value!r}")
    try:
        return tuple(int(text[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid hex colour {value!r}") from exc


def _cmd_pack(args: argparse.Namespace) -> int:
    frames, names = _load_frames(args.frames)
    print(f"loaded {len(frames)} frames from {args.frames}", file=sys.stderr)

    if not args.no_key:
        frames = [unmix_chroma(f[..., :3], background=args.background) for f in frames]
        print(f"keyed against #{'%02X%02X%02X' % args.background}", file=sys.stderr)

    if args.drift_guard > 0:
        frames = palette_drift_guard(frames, strength=args.drift_guard)

    normalized = normalize_state(frames, anchor_mode=args.anchor_mode, padding=args.padding)
    print(
        f"normalized to {normalized.canvas_size[0]}x{normalized.canvas_size[1]}, "
        f"pivot {normalized.pivots[0][0]:.3f},{normalized.pivots[0][1]:.3f}",
        file=sys.stderr,
    )

    state = StateInput(
        frames=normalized.frames,
        pivots=normalized.pivots,
        fps=args.fps,
        loop=args.loop,
    )
    asset_id = args.id or args.out.name
    sheet, manifest = pack({args.state: state}, asset_id=asset_id, pixels_per_unit=args.ppu)

    write_sheet(sheet, args.out)
    manifest.write(args.out)
    (args.out / "provenance.json").write_text(
        json.dumps(
            {
                "pipelineVersion": PIPELINE_VERSION,
                "source": str(args.frames),
                "sourceFrames": names,
                "keyed": not args.no_key,
                "background": list(args.background),
                "driftGuard": args.drift_guard,
                "anchorMode": args.anchor_mode,
                "provider": None,
                "model": None,
            },
            indent=2,
        )
        + "\n"
    )
    print(
        f"wrote {args.out}/sheet.png "
        f"({manifest.sheet_size[0]}x{manifest.sheet_size[1]}, "
        f"{manifest.frame_count} frames) + manifest.json"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sprite-a-matic",
        description="Reference image in, game-ready animated sprite sheets out.",
    )
    parser.add_argument("--version", action="version", version=PIPELINE_VERSION)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser(
        "pack",
        help="run the offline pipeline (key, normalize, pack) over a frame directory",
    )
    p.add_argument("frames", type=Path, help="directory of frames, in sorted filename order")
    p.add_argument("-o", "--out", type=Path, required=True, help="output asset directory")
    p.add_argument("--state", default="default", help="state name, e.g. walk_s")
    p.add_argument("--id", default=None, help="asset id (defaults to the output dir name)")
    p.add_argument("--fps", type=int, default=12)
    p.add_argument("--ppu", type=int, default=64, help="pixels per unit for the engine")
    p.add_argument("--padding", type=int, default=2, help="transparent margin on the canvas")
    p.add_argument(
        "--anchor-mode",
        choices=("locked", "per_frame"),
        default="locked",
        help="locked pins the contact point across the state (right for cycles)",
    )
    p.add_argument(
        "--background",
        type=_parse_hex_color,
        default=MAGENTA,
        help="chroma colour to key out (default FF00FF)",
    )
    p.add_argument(
        "--drift-guard",
        type=float,
        default=0.5,
        metavar="0..1",
        help="pull frame colour statistics toward the state average; 0 disables",
    )
    loop = p.add_mutually_exclusive_group()
    loop.add_argument("--loop", dest="loop", action="store_true", default=True)
    loop.add_argument("--no-loop", dest="loop", action="store_false")
    p.add_argument(
        "--no-key",
        action="store_true",
        help="frames already have true alpha; skip chroma keying",
    )
    p.set_defaults(func=_cmd_pack)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
