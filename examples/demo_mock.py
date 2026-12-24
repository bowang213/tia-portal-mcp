#!/usr/bin/env python3
"""End-to-end demo on the mock backend — no Siemens software needed.

    python examples/demo_mock.py

Walks the exact workflow an agent follows in 博途: open project, create an
SCL motor FB, compile, start simulation, press start, watch the seal-in
hold, press stop, watch it drop. Prints compact JSON like the MCP tools
return, plus a token estimate per step.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tia_portal_mcp.backends import MockBackend
from tia_portal_mcp.compact import estimate_tokens
from tia_portal_mcp.service import TiaService


def show(step: str, payload: dict) -> None:
    text = json.dumps(payload, ensure_ascii=False)
    print(f"\n== {step}  (~{estimate_tokens(text)} tokens)")
    print(text)


def main() -> None:
    svc = TiaService(backend=MockBackend(),
                     audit_path=Path(__file__).with_name("demo-audit.jsonl"))

    show("tia_status", svc.tia_status())
    show("tia_open_project", svc.tia_open_project("D:/Projects/MotorLine.ap19"))

    scl = (Path(__file__).with_name("motor_control.scl")
           .read_text(encoding="utf-8"))
    show("tia_create_block FB_MotorControl",
         svc.tia_create_block("FB_MotorControl", "FB", scl))
    show("tia_list_blocks", svc.tia_list_blocks())
    show("tia_compile", svc.tia_compile())

    show("sim_start", svc.sim_start())
    show("press Start (write input)", svc.sim_write_tags({"StartPB": True}))
    show("sim_scan x1 -> motor runs", svc.sim_scan(1))
    show("release Start", svc.sim_write_tags({"StartPB": False}))
    show("sim_scan x10 -> seal-in holds", svc.sim_scan(10))
    show("press Stop", svc.sim_write_tags({"StopPB": True}))
    show("sim_scan x1 -> motor stops", svc.sim_scan(1))
    show("sim_read_tags", svc.sim_read_tags(["MotorRun", "RunSeconds"]))
    show("sim_stop", svc.sim_stop())
    show("tia_save_project", svc.tia_save_project())

    print("\nDemo OK: motor started, sealed in, stopped — all via compact "
          "structured calls, zero screenshots.")


if __name__ == "__main__":
    main()
