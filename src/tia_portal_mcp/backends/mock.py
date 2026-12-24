"""MockBackend: a fully working in-memory TIA project + PLCSIM-style sim.

Runs anywhere (Linux/macOS/Windows, CI) with no Siemens software. It models
the workflow an engineer follows in 博途 — open project, edit SCL blocks,
compile, start simulation, force inputs, watch outputs scan by scan — so
agents and tests can exercise the whole tool surface before touching a real
machine. Simulation evaluates a classic motor start/stop seal-in circuit,
the same logic as examples/motor_control.scl.
"""

from __future__ import annotations

import os
from typing import Any

from ..compact import content_hash
from ..scl import check_scl
from .base import BackendError

DEFAULT_TAGS: dict[str, Any] = {
    "StartPB": False,    # I0.0 start pushbutton (momentary)
    "StopPB": False,     # I0.1 stop pushbutton (momentary, NC in field)
    "EStopOK": True,     # I0.2 emergency stop healthy
    "OverloadOK": True,  # I0.3 thermal overload healthy
    "MotorRun": False,   # Q0.0 contactor output
    "RunLamp": False,    # Q0.1
    "FaultLamp": False,  # Q0.2
    "RunSeconds": 0,     # accumulated run time, 1 per 10 scans (100 ms scan)
}

MAIN_OB_SOURCE = """\
ORGANIZATION_BLOCK "Main"
{ S7_Optimized_Access := 'TRUE' }
VERSION : 0.1
BEGIN
    // Cyclic program: call the motor FB instance.
    "Motor1_DB"(Start := "StartPB", Stop := "StopPB");
END_ORGANIZATION_BLOCK
"""


class MockBackend:
    name = "mock"

    def __init__(self) -> None:
        self._project: dict | None = None
        self._blocks: dict[str, dict] = {}
        self._sim_running = False
        self._tags: dict[str, Any] = dict(DEFAULT_TAGS)
        self._scan_count = 0
        self._run_scans = 0
        self._compiled_ok = False

    # -- project ---------------------------------------------------------
    def status(self) -> dict:
        return {
            "backend": self.name,
            "tia_installed": False,
            "project_open": self._project is not None,
            "project": self._project["name"] if self._project else None,
            "simulation": "running" if self._sim_running else "stopped",
            "target": "simulation",  # simulation is always the default target
        }

    def open_project(self, path: str) -> dict:
        if not isinstance(path, str) or not path.strip():
            raise BackendError("Project path must be a non-empty string.")
        name = os.path.splitext(os.path.basename(path.rstrip("/\\")))[0] or "Untitled"
        self._project = {"name": name, "path": path}
        self._blocks = {}
        self._tags = dict(DEFAULT_TAGS)
        self._sim_running = False
        self._scan_count = 0
        self._run_scans = 0
        self._compiled_ok = False
        self.create_block("Main", "OB", MAIN_OB_SOURCE)
        return {"opened": name, "path": path, "devices": self._devices()}

    def close_project(self) -> dict:
        self._require_project()
        name = self._project["name"]  # type: ignore[index]
        self._project = None
        self._blocks = {}
        self._sim_running = False
        return {"closed": name}

    def save_project(self) -> dict:
        self._require_project()
        return {"saved": self._project["name"], "path": self._project["path"]}  # type: ignore[index]

    def _devices(self) -> list[dict]:
        return [
            {"name": "PLC_1", "type": "CPU 1511-1 PN", "family": "S7-1500"},
            {"name": "HMI_1", "type": "KTP700 Basic", "family": "HMI"},
        ]

    def project_tree(self) -> dict:
        self._require_project()
        return {
            "id": "project",
            "role": "project",
            "name": self._project["name"],  # type: ignore[index]
            "children": [
                {
                    "id": f"device:{d['name']}",
                    "role": "device",
                    "name": f"{d['name']} [{d['type']}]",
                    "children": [
                        {
                            "id": "folder:Program blocks",
                            "role": "folder",
                            "name": "Program blocks",
                            "children": [
                                {
                                    "id": f"block:{b['name']}",
                                    "role": "block",
                                    "name": f"{b['name']} ({b['type']})",
                                }
                                for b in self._blocks.values()
                            ],
                        },
                        {"id": "folder:PLC tags", "role": "folder", "name": "PLC tags"},
                    ],
                }
                for d in self._devices()
            ],
        }

    # -- blocks ----------------------------------------------------------
    def list_blocks(self) -> list[dict]:
        self._require_project()
        return [
            {
                "name": b["name"],
                "type": b["type"],
                "language": b["language"],
                "hash": content_hash(b["source"]),
                "lines": b["source"].count("\n") + 1,
            }
            for b in self._blocks.values()
        ]

    def get_block(self, name: str) -> dict:
        block = self._require_block(name)
        return {**block, "hash": content_hash(block["source"])}

    def create_block(self, name: str, block_type: str, source: str) -> dict:
        self._require_project()
        if (not isinstance(name, str) or not name.strip()
                or name != name.strip() or "/" in name or "\\" in name):
            raise BackendError(
                f"Invalid block name {name!r}; use a non-empty name "
                "without leading/trailing spaces or path separators.")
        block_type = block_type.upper()
        if block_type not in ("OB", "FB", "FC", "DB"):
            raise BackendError(f"Unsupported block type {block_type!r}; use OB/FB/FC/DB.")
        if name in self._blocks:
            raise BackendError(f"Block {name!r} already exists; use tia_update_block.")
        self._blocks[name] = {
            "name": name,
            "type": block_type,
            "language": "SCL",
            "source": source,
        }
        self._compiled_ok = False
        return {"created": name, "type": block_type, "hash": content_hash(source)}

    def update_block(self, name: str, source: str) -> dict:
        block = self._require_block(name)
        old_hash = content_hash(block["source"])
        block["source"] = source
        self._compiled_ok = False
        return {"updated": name, "old_hash": old_hash, "hash": content_hash(source)}

    def delete_block(self, name: str) -> dict:
        self._require_block(name)
        del self._blocks[name]
        self._compiled_ok = False
        return {"deleted": name}

    # -- compile ---------------------------------------------------------
    def compile(self, target: str | None = None) -> list[dict]:
        self._require_project()
        blocks = (
            [self._require_block(target)] if target else list(self._blocks.values())
        )
        messages: list[dict] = []
        for block in blocks:
            messages.extend(check_scl(block["name"], block["type"], block["source"]))
        if target is None:
            # Only a full compile proves the project is simulation-ready;
            # compiling one clean block must not mask errors in others.
            self._compiled_ok = not any(
                m["severity"] == "error" for m in messages)
        return messages

    # -- simulation (PLCSIM-style) ---------------------------------------
    def sim_start(self) -> dict:
        self._require_project()
        if not self._compiled_ok:
            messages = self.compile()
            if any(m["severity"] == "error" for m in messages):
                raise BackendError(
                    "Cannot start simulation: compile errors present. "
                    "Run tia_compile and fix errors first."
                )
        self._sim_running = True
        return {"simulation": "running", "target": "PLCSIM (mock)", "scan_ms": 100}

    def sim_stop(self) -> dict:
        self._sim_running = False
        self._tags["MotorRun"] = False
        self._tags["RunLamp"] = False
        return {"simulation": "stopped"}

    def sim_read_tags(self, tags: list[str]) -> dict[str, Any]:
        unknown = [t for t in tags if t not in self._tags]
        if unknown:
            raise BackendError(
                f"Unknown tag(s): {', '.join(unknown)}. "
                f"Known tags: {', '.join(sorted(self._tags))}"
            )
        return {t: self._tags[t] for t in tags}

    def sim_write_tags(self, values: dict[str, Any]) -> dict:
        unknown = [t for t in values if t not in self._tags]
        if unknown:
            raise BackendError(f"Unknown tag(s): {', '.join(unknown)}")
        outputs = {"MotorRun", "RunLamp", "FaultLamp", "RunSeconds"}
        forced_outputs = [t for t in values if t in outputs]
        if forced_outputs:
            raise BackendError(
                f"Refusing to force output tag(s) {forced_outputs}; "
                "write inputs and let the scan cycle drive outputs."
            )
        for tag, value in values.items():
            expected = type(DEFAULT_TAGS[tag])
            if not isinstance(value, expected) or (
                    expected is not bool and isinstance(value, bool)):
                raise BackendError(
                    f"Tag {tag!r} expects {expected.__name__}, "
                    f"got {type(value).__name__} ({value!r}).")
        self._tags.update(values)
        return {"written": values}

    def sim_scan(self, cycles: int = 1) -> dict:
        """Run N scan cycles of the motor seal-in logic.

        MotorRun = (StartPB OR MotorRun) AND NOT StopPB AND EStopOK
                   AND OverloadOK        (classic 自锁 / seal-in)
        """
        if not self._sim_running:
            raise BackendError("Simulation is not running; call sim_start first.")
        if isinstance(cycles, bool) or not isinstance(cycles, int) or cycles < 1:
            raise BackendError(
                f"cycles must be a positive integer, got {cycles!r}.")
        cycles = min(cycles, 10_000)
        for _ in range(cycles):
            self._scan_count += 1
            t = self._tags
            t["MotorRun"] = bool(
                (t["StartPB"] or t["MotorRun"])
                and not t["StopPB"]
                and t["EStopOK"]
                and t["OverloadOK"]
            )
            t["RunLamp"] = t["MotorRun"]
            t["FaultLamp"] = not (t["EStopOK"] and t["OverloadOK"])
            if t["MotorRun"]:
                self._run_scans += 1
                t["RunSeconds"] = self._run_scans // 10
        return {
            "scans": cycles,
            "total_scans": self._scan_count,
            "tags": dict(self._tags),
        }

    # -- helpers ---------------------------------------------------------
    def _require_project(self) -> None:
        if self._project is None:
            raise BackendError("No project open; call tia_open_project first.")

    def _require_block(self, name: str) -> dict:
        self._require_project()
        if name not in self._blocks:
            known = ", ".join(sorted(self._blocks)) or "(none)"
            raise BackendError(f"Block {name!r} not found. Existing blocks: {known}")
        return self._blocks[name]
