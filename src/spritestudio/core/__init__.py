"""The deterministic core: stages 4-6. Pure, offline, unit-tested (see ``D3``)."""

from .alpha import alpha_bbox, unmix_chroma
from .normalize import ground_contact, normalize_state, palette_drift_guard
from .pack import StateInput, pack, write_sheet

__all__ = [
    "alpha_bbox",
    "unmix_chroma",
    "ground_contact",
    "normalize_state",
    "palette_drift_guard",
    "StateInput",
    "pack",
    "write_sheet",
]
