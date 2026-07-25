"""The output contract: what an engine reads instead of a slicing grid.

Two coordinate conventions live in this file and they are *different on purpose*.
Getting them confused is the classic sprite-importer bug, so both are recorded
explicitly in the emitted JSON rather than left to a reader's assumption:

- **Frame rects are top-left origin**, in pixels, matching PNG tooling and
  Aseprite's own sheet format. That keeps :func:`to_aseprite_dict` trivial and
  means anything that already parses Aseprite sheets parses ours.
- **Pivots are bottom-left origin**, normalized 0..1, matching Unity's
  ``SpriteMetaData.pivot`` (0.5, 0 = bottom-center). An engine importer
  converting rects flips y once: ``unityY = sheetHeight - (y + h)``.

Rects are absolute, not "cell N of a grid", so repacking a sheet cannot silently
invalidate a manifest. Pivots are per-frame, which is what stops a character
jittering when a limb changes the silhouette's bounding box.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1


@dataclass(frozen=True)
class Frame:
    """One frame's placement in the atlas.

    Args:
        rect: ``(x, y, w, h)`` in sheet pixels, top-left origin.
        pivot: ``(x, y)`` normalized within the frame, bottom-left origin.
        duration_ms: How long this frame is held. Non-uniform timing is
            supported so an anticipation frame can be held longer than the
            frames around it.
    """

    rect: tuple[int, int, int, int]
    pivot: tuple[float, float]
    duration_ms: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "rect": list(self.rect),
            "pivot": [round(self.pivot[0], 6), round(self.pivot[1], 6)],
            "durationMs": self.duration_ms,
        }


@dataclass
class State:
    """One animation state — ``walk_s``, ``idle_n``, ``attack_e``."""

    fps: int
    loop: bool
    frames: list[Frame] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "fps": self.fps,
            "loop": self.loop,
            "frames": [f.to_dict() for f in self.frames],
        }


@dataclass
class Manifest:
    """Everything an engine needs to import a sheet with no manual slicing."""

    id: str
    sheet: str
    sheet_size: tuple[int, int]
    pixels_per_unit: int = 64
    states: dict[str, State] = field(default_factory=dict)

    def add_state(self, name: str, state: State) -> None:
        self.states[name] = state

    @property
    def frame_count(self) -> int:
        return sum(len(s.frames) for s in self.states.values())

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": SCHEMA_VERSION,
            "id": self.id,
            "sheet": self.sheet,
            "sheetSize": list(self.sheet_size),
            "pixelsPerUnit": self.pixels_per_unit,
            # Self-describing so an importer never has to guess. See module docstring.
            "rectOrigin": "top-left",
            "pivotOrigin": "bottom-left",
            "states": {name: s.to_dict() for name, s in sorted(self.states.items())},
        }

    def to_aseprite_dict(self) -> dict[str, Any]:
        """Export in Aseprite's ``json-array`` shape for tool compatibility.

        Aseprite has no pivot concept, so pivots are dropped here — this export
        is for interchange and hand-editing, never the authoritative record.
        States become frame tags, which is how Aseprite models them.
        """
        frames: list[dict[str, Any]] = []
        tags: list[dict[str, Any]] = []
        index = 0

        for name, state in sorted(self.states.items()):
            tags.append(
                {
                    "name": name,
                    "from": index,
                    "to": index + len(state.frames) - 1,
                    "direction": "forward",
                }
            )
            for i, frame in enumerate(state.frames):
                x, y, w, h = frame.rect
                frames.append(
                    {
                        "filename": f"{name}_{i}",
                        "frame": {"x": x, "y": y, "w": w, "h": h},
                        "rotated": False,
                        "trimmed": False,
                        "spriteSourceSize": {"x": 0, "y": 0, "w": w, "h": h},
                        "sourceSize": {"w": w, "h": h},
                        "duration": frame.duration_ms,
                    }
                )
                index += 1

        return {
            "frames": frames,
            "meta": {
                "app": "sprite-a-matic",
                "version": str(SCHEMA_VERSION),
                "image": self.sheet,
                "format": "RGBA8888",
                "size": {"w": self.sheet_size[0], "h": self.sheet_size[1]},
                "scale": "1",
                "frameTags": tags,
            },
        }

    def write(self, out_dir: Path) -> Path:
        """Write ``manifest.json`` and ``sheet.aseprite.json`` into *out_dir*."""
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        path = out_dir / "manifest.json"
        # sort_keys=False: to_dict already orders deliberately, and stable output
        # matters because these files are diffed and content-hashed.
        path.write_text(json.dumps(self.to_dict(), indent=2) + "\n")
        (out_dir / "sheet.aseprite.json").write_text(
            json.dumps(self.to_aseprite_dict(), indent=2) + "\n"
        )
        return path

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Manifest:
        version = data.get("schemaVersion")
        if version != SCHEMA_VERSION:
            raise ValueError(
                f"unsupported manifest schemaVersion {version!r}; "
                f"this build reads {SCHEMA_VERSION}"
            )
        manifest = cls(
            id=data["id"],
            sheet=data["sheet"],
            sheet_size=tuple(data["sheetSize"]),  # type: ignore[arg-type]
            pixels_per_unit=data.get("pixelsPerUnit", 64),
        )
        for name, raw in data.get("states", {}).items():
            manifest.add_state(
                name,
                State(
                    fps=raw["fps"],
                    loop=raw["loop"],
                    frames=[
                        Frame(
                            rect=tuple(f["rect"]),  # type: ignore[arg-type]
                            pivot=tuple(f["pivot"]),  # type: ignore[arg-type]
                            duration_ms=f["durationMs"],
                        )
                        for f in raw["frames"]
                    ],
                ),
            )
        return manifest

    @classmethod
    def read(cls, path: Path) -> Manifest:
        return cls.from_dict(json.loads(Path(path).read_text()))
