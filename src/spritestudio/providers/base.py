"""Provider interfaces — the only layer allowed to touch the network.

``core`` is pure and offline (``D3``). Everything that costs money or calls a
model lives behind these protocols, for two reasons:

1. Models churn faster than pipelines. Sora 2's API shuts off 2026-09-24; prices
   and names in ``docs/RESEARCH.md`` §3 will all move. A model name must never
   reach ``core``.
2. The three motion strategies (grid image, image-to-video, pose-conditioned)
   produce the same thing — an ordered list of chroma-background frames — so they
   are interchangeable behind :class:`MotionProvider` and can be compared on
   real output rather than argued about in advance.

**Nothing here is implemented yet.** These are the shapes the implementations
must satisfy.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, Sequence, runtime_checkable

import numpy as np

from ..core.alpha import MAGENTA


@dataclass(frozen=True)
class StyleAnchors:
    """The persisted style state a project conditions every generation on.

    This is the mechanism that makes output look like one game instead of one
    afternoon of prompting, and it is state that lives in the project rather
    than text pasted into a prompt. Limits mirror what Makko exposes and what
    current models actually honour.
    """

    references: tuple[Path, ...] = ()
    per_call: int = 3
    notes: str = ""

    MAX_REFERENCES = 16

    def __post_init__(self) -> None:
        if len(self.references) > self.MAX_REFERENCES:
            raise ValueError(
                f"at most {self.MAX_REFERENCES} reference images, got {len(self.references)}"
            )
        if not 1 <= self.per_call <= max(1, len(self.references) or 1):
            raise ValueError(f"per_call {self.per_call} outside 1..{len(self.references)}")

    def select(self, count: int | None = None) -> tuple[Path, ...]:
        """Pick the references to send with one call, deterministically."""
        n = self.per_call if count is None else count
        return self.references[: min(n, len(self.references))]


@dataclass(frozen=True)
class GenerationRequest:
    """What to generate, and everything needed to reproduce it later."""

    prompt: str
    anchors: StyleAnchors
    seed: int
    background: tuple[int, int, int] = MAGENTA
    width: int = 1024
    height: int = 1024
    extra: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class Provenance:
    """Written next to every asset as ``provenance.json``.

    Not optional. It is how one asset gets regenerated in a consistent style six
    months from now, and how per-asset commercial-rights posture stays auditable
    instead of a guess — different providers, different terms.
    """

    provider: str
    model: str
    prompt: str
    seed: int
    references: tuple[str, ...]
    pipeline_version: str
    cost_usd: float | None = None


@dataclass(frozen=True)
class GenerationResult:
    """Frames as generated, before any of stages 4-6 touch them."""

    frames: list[np.ndarray]
    provenance: Provenance


@runtime_checkable
class IdentityProvider(Protocol):
    """Stage 2 — reference image to a canonical, style-locked character sheet.

    The highest-leverage call in the pipeline. You do not animate straight from a
    user's photo; you first spend one call turning it into a clean, known-scale,
    plain-background canonical sheet, and animate *that*. Makko's credit ladder
    (5 for a still, 12 for a reference sheet, 45 for an animation) implies the
    same two-stage shape.
    """

    name: str

    def character_sheet(self, reference: Path, request: GenerationRequest) -> GenerationResult:
        """Produce a canonical character sheet from one reference image."""
        ...

    def turnaround(
        self, sheet: np.ndarray, directions: int, request: GenerationRequest
    ) -> GenerationResult:
        """Produce *directions* facings (typically 8) of an already-locked sheet.

        The known weak point of the AI path — see ``DECISIONS.md`` open questions.
        """
        ...


@runtime_checkable
class MotionProvider(Protocol):
    """Stage 3 — canonical sheet plus a state name to ordered raw frames.

    Implementations are the three strategies in ``docs/RESEARCH.md`` §3. They
    differ wildly in cost and character; they do not differ in output shape.
    """

    name: str

    def animate(
        self, sheet: np.ndarray, state: str, frame_count: int, request: GenerationRequest
    ) -> GenerationResult:
        """Generate *frame_count* frames of *state* on the request's background."""
        ...


@runtime_checkable
class MattingProvider(Protocol):
    """Fallback alpha for inputs that were not generated on a chroma background.

    Chroma unmix (``D5``) is the primary path and needs no model. This exists for
    reference images a user drops in, where we do not control the background.
    Prefer BiRefNet variants — BRIA RMBG-2.0's weights need a paid commercial
    license.
    """

    name: str

    def alpha(self, rgb: np.ndarray) -> np.ndarray:
        """Return an ``(H, W)`` float32 alpha matte in 0..1."""
        ...


def frames_are_uniform(frames: Sequence[np.ndarray]) -> bool:
    """True if every frame shares one shape — a cheap sanity check on provider output."""
    return len({f.shape for f in frames}) <= 1
