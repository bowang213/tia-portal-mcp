"""Backend selection.

``mock`` works everywhere (in-memory simulated project + PLCSIM-style scan).
``openness`` talks to a real TIA Portal on Windows via Siemens Openness.
``auto`` picks openness when a TIA install is detectable, else mock.
"""

from __future__ import annotations

import os

from .base import Backend, BackendError
from .mock import MockBackend

__all__ = ["Backend", "BackendError", "MockBackend", "make_backend"]


def make_backend(kind: str | None = None) -> Backend:
    kind = (kind or os.environ.get("TIA_MCP_BACKEND") or "auto").lower()
    if kind == "mock":
        return MockBackend()
    if kind in ("openness", "auto"):
        from .openness import OpennessBackend, detect_tia_install

        if kind == "openness" or detect_tia_install():
            return OpennessBackend()
        return MockBackend()
    raise BackendError(f"Unknown backend: {kind!r} (use mock, openness, or auto)")
