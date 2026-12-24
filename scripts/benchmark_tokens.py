#!/usr/bin/env python3
"""Compare payload cost: screenshot Computer Use vs. this server.

Task: "open project, add a motor FB, compile, start sim, verify seal-in".

Screenshot route estimate: each step sends a 1920x1080 screenshot. Vision
models bill roughly 1,500-2,500 tokens per such image; we use 1,800, plus
~200 tokens of reasoning/action text per step. 12 steps is optimistic for
clicking through 博途 dialogs.

This server: measured from the actual mock demo payloads (estimate_tokens).
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tia_portal_mcp.backends import MockBackend
from tia_portal_mcp.compact import estimate_tokens
from tia_portal_mcp.service import TiaService

SCREENSHOT_TOKENS_PER_STEP = 1800 + 200
SCREENSHOT_STEPS = 12


def measure() -> list[tuple[str, int]]:
    svc = TiaService(backend=MockBackend(),
                     audit_path=Path(tempfile.mkdtemp()) / "audit.jsonl")
    scl = (Path(__file__).resolve().parents[1] / "examples" / "motor_control.scl"
           ).read_text(encoding="utf-8")
    steps: list[tuple[str, dict]] = [
        ("tia_status", svc.tia_status()),
        ("tia_open_project", svc.tia_open_project("MotorLine.ap19")),
        ("tia_create_block", svc.tia_create_block("FB_MotorControl", "FB", scl)),
        ("tia_compile", svc.tia_compile()),
        ("sim_start", svc.sim_start()),
        ("sim_write_tags Start", svc.sim_write_tags({"StartPB": True})),
        ("sim_scan", svc.sim_scan(1)),
        ("sim_write_tags release", svc.sim_write_tags({"StartPB": False})),
        ("sim_scan seal-in", svc.sim_scan(10)),
    ]
    # Measure the exact wire format the server sends: compact JSON text.
    return [(name, estimate_tokens(
        json.dumps(p, ensure_ascii=False, separators=(",", ":"))))
        for name, p in steps]


def main() -> None:
    rows = measure()
    print(f"{'step':<26} {'tokens':>8}")
    for name, tokens in rows:
        print(f"{name:<26} {tokens:>8}")
    ours = sum(t for _, t in rows)
    theirs = SCREENSHOT_TOKENS_PER_STEP * SCREENSHOT_STEPS
    print("-" * 36)
    print(f"{'tia-portal-mcp total':<26} {ours:>8}")
    print(f"{'screenshot route (est.)':<26} {theirs:>8}")
    print(f"\n~{theirs / ours:.0f}x fewer tokens, and every step is a "
          "structured, verifiable call instead of a pixel guess.")


if __name__ == "__main__":
    main()
