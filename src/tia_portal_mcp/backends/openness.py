"""OpennessBackend: real TIA Portal （博途） integration on Windows.

Uses Siemens TIA Portal Openness (Siemens.Engineering.dll) through
pythonnet. This is the *programmatic* route a human engineer would prefer
over clicking: open the project, export/import blocks as external SCL
sources, compile through ICompilable, save — all as structured data.

STATUS — read before relying on this:
- Implemented: install auto-detection (V17-V20), DLL loading, attach to a
  running TIA Portal process or start one with UI, open/save/close project,
  enumerate devices and program blocks, export a block to SCL text, compile
  a device via ICompilable. Block import is NOT implemented yet: it raises
  a clear error instead of pretending to work.
- Needs on-machine verification: exact Openness API shapes differ slightly
  between TIA versions; block export/import and compile message mapping
  must be verified against a real Windows + 博途 installation (the author
  developed this on Linux against the mock backend). Simulation tag access
  here raises a clear error: PLCSIM Advanced exposes its own API
  (Siemens.Simatic.Simulation.Runtime) which is on the roadmap; until then
  use the mock backend for simulation or drive PLCSIM via uia_act.

Prerequisites on the Windows machine:
- TIA Portal V17+ with the Openness option installed.
- The Windows user must be in the "Siemens TIA Openness" user group.
- First launch shows a whitelist/security prompt for this application;
  accept it once in the TIA Portal UI (like a human would).
- pip install "tia-portal-mcp[windows]"  (pythonnet, pywinauto, comtypes)
- Optional: set TIA_PORTAL_PATH to the folder containing
  Siemens.Engineering.dll (usually ...\\Portal V19\\PublicAPI\\V19).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from .base import BackendError

SUPPORTED_VERSIONS = ("V20", "V19", "V18", "V17")


def detect_tia_install() -> Path | None:
    """Locate Siemens.Engineering.dll. Returns its folder or None."""
    env = os.environ.get("TIA_PORTAL_PATH")
    if env:
        p = Path(env)
        if (p / "Siemens.Engineering.dll").exists():
            return p
        if p.name == "Siemens.Engineering.dll" and p.exists():
            return p.parent
    if sys.platform != "win32":
        return None
    roots = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Siemens" / "Automation",
    ]
    for root in roots:
        for version in SUPPORTED_VERSIONS:
            for candidate in (
                root / f"Portal {version}" / "PublicAPI" / version,
                root / f"Portal {version}" / "Bin" / "PublicAPI",
            ):
                if (candidate / "Siemens.Engineering.dll").exists():
                    return candidate
    return None


class OpennessBackend:
    name = "openness"

    def __init__(self, install_path: str | Path | None = None) -> None:
        self._install = Path(install_path) if install_path else detect_tia_install()
        self._tia = None        # Siemens.Engineering.TiaPortal instance
        self._project = None    # Siemens.Engineering.Project
        self._engineering = None  # loaded Siemens.Engineering module

    # -- plumbing --------------------------------------------------------
    def _require_windows_tia(self) -> None:
        if sys.platform != "win32":
            raise BackendError(
                "OpennessBackend requires Windows with TIA Portal （博途） "
                "installed. On this machine use the mock backend "
                "(TIA_MCP_BACKEND=mock) for development and simulation."
            )
        if self._install is None:
            raise BackendError(
                "Siemens.Engineering.dll not found. Install TIA Portal "
                "V17-V20 with Openness, or set TIA_PORTAL_PATH to the "
                "PublicAPI folder containing Siemens.Engineering.dll."
            )

    def _load_engineering(self):
        if self._engineering is not None:
            return self._engineering
        self._require_windows_tia()
        try:
            import clr  # pythonnet
        except ImportError as exc:
            raise BackendError(
                'pythonnet is not installed. Run: pip install "tia-portal-mcp[windows]"'
            ) from exc
        sys.path.append(str(self._install))
        clr.AddReference(str(self._install / "Siemens.Engineering.dll"))  # type: ignore[attr-defined]
        import Siemens.Engineering as engineering  # type: ignore[import-not-found]

        self._engineering = engineering
        return engineering

    def _attach_or_start(self):
        """Attach to a running TIA Portal (human already has it open) or
        start one with UI so the engineer can watch what the agent does."""
        eng = self._load_engineering()
        if self._tia is not None:
            return self._tia
        processes = list(eng.TiaPortal.GetProcesses())
        if processes:
            self._tia = processes[0].Attach()
        else:
            self._tia = eng.TiaPortal(eng.TiaPortalMode.WithUserInterface)
        return self._tia

    # -- project ---------------------------------------------------------
    def status(self) -> dict:
        return {
            "backend": self.name,
            "platform": sys.platform,
            "tia_installed": self._install is not None,
            "tia_path": str(self._install) if self._install else None,
            "project_open": self._project is not None,
            "target": "simulation",
        }

    def open_project(self, path: str) -> dict:
        tia = self._attach_or_start()
        from System.IO import FileInfo  # type: ignore[import-not-found]

        self._project = tia.Projects.Open(FileInfo(path))
        return {"opened": str(self._project.Name), "path": path}

    def close_project(self) -> dict:
        self._require_project()
        name = str(self._project.Name)
        self._project.Close()
        self._project = None
        return {"closed": name}

    def save_project(self) -> dict:
        self._require_project()
        self._project.Save()
        return {"saved": str(self._project.Name)}

    def project_tree(self) -> dict:
        self._require_project()
        devices = []
        for device in self._project.Devices:
            devices.append({
                "id": f"device:{device.Name}",
                "role": "device",
                "name": str(device.Name),
                "children": [
                    {"id": f"block:{b.Name}", "role": "block", "name": str(b.Name)}
                    for b in self._iter_blocks(device)
                ],
            })
        return {
            "id": "project", "role": "project",
            "name": str(self._project.Name), "children": devices,
        }

    # -- blocks ----------------------------------------------------------
    def _iter_blocks(self, device):
        """Yield PlcBlock objects under a device's software container."""
        eng = self._engineering
        for item in device.DeviceItems:
            container = item.GetService[eng.HW.Features.SoftwareContainer]()
            software = getattr(container, "Software", None) if container else None
            if software is not None and hasattr(software, "BlockGroup"):
                yield from self._walk_block_group(software.BlockGroup)

    def _walk_block_group(self, group):
        for block in group.Blocks:
            yield block
        for subgroup in group.Groups:
            yield from self._walk_block_group(subgroup)

    def _find_block(self, name: str):
        self._require_project()
        for device in self._project.Devices:
            for block in self._iter_blocks(device):
                if str(block.Name) == name:
                    return block
        raise BackendError(f"Block {name!r} not found in project.")

    def list_blocks(self) -> list[dict]:
        self._require_project()
        out = []
        for device in self._project.Devices:
            for block in self._iter_blocks(device):
                out.append({
                    "name": str(block.Name),
                    # .NET class name (e.g. FB/FC/OB/DB subclass); the
                    # programming language is a separate field, as in mock.
                    "type": type(block).__name__,
                    "language": str(getattr(block, "ProgrammingLanguage", "")),
                    "number": int(getattr(block, "Number", 0) or 0),
                })
        return out

    def get_block(self, name: str) -> dict:
        """Export the block as external SCL source text."""
        import tempfile

        block = self._find_block(name)
        with tempfile.TemporaryDirectory() as tmp:
            export_path = Path(tmp) / f"{name}.scl"
            from System.IO import FileInfo  # type: ignore[import-not-found]

            # PlcBlock.Export exists on SCL/LAD blocks in V17+; verify on
            # the target version (see module STATUS note).
            block.Export(FileInfo(str(export_path)), self._engineering.ExportOptions.WithDefaults)
            source = export_path.read_text(encoding="utf-8", errors="replace")
        from ..compact import content_hash

        return {"name": name, "language": "SCL", "source": source,
                "hash": content_hash(source)}

    def create_block(self, name: str, block_type: str, source: str) -> dict:
        return self._import_source(name, source)

    def update_block(self, name: str, source: str) -> dict:
        return self._import_source(name, source)

    def _import_source(self, name: str, source: str) -> dict:
        """Import SCL as an external source and generate the block.

        TODO(verify-on-windows): external-source import + GenerateBlocksFromSource
        call shapes vary by version; confirm against 博途 V19/V20.
        """
        raise BackendError(
            "Openness block import is implemented as a skeleton and needs "
            "verification on a real Windows + TIA Portal machine before use. "
            "Use the mock backend to develop block logic, or import the SCL "
            "file manually via External source files in the TIA UI."
        )

    def delete_block(self, name: str) -> dict:
        block = self._find_block(name)
        block.Delete()
        return {"deleted": name}

    # -- compile ---------------------------------------------------------
    def compile(self, target: str | None = None) -> list[dict]:
        self._require_project()
        eng = self._engineering
        messages: list[dict] = []
        for device in self._project.Devices:
            if target and str(device.Name) != target:
                continue
            for item in device.DeviceItems:
                compilable = item.GetService[eng.Compiler.ICompilable]()
                if compilable is None:
                    continue
                result = compilable.Compile()
                messages.extend(self._map_compile_messages(result))
        return messages

    @staticmethod
    def _map_compile_messages(result) -> list[dict]:
        out: list[dict] = []

        def walk(msg) -> None:
            state = str(getattr(msg, "State", "")).lower()
            if state in ("error", "warning"):
                out.append({
                    "severity": state,
                    "block": str(getattr(msg, "Path", "") or ""),
                    "message": str(getattr(msg, "Description", "") or msg),
                })
            for child in getattr(msg, "Messages", []) or []:
                walk(child)

        for message in getattr(result, "Messages", []) or []:
            walk(message)
        return out

    # -- simulation --------------------------------------------------------
    def _sim_unsupported(self):
        raise BackendError(
            "Real PLCSIM tag access is not wired up yet (roadmap: PLCSIM "
            "Advanced Simulation Runtime API). Use the mock backend for "
            "simulation, or start PLCSIM in the TIA UI and drive it with "
            "uia_snapshot/uia_act."
        )

    def sim_start(self) -> dict:
        self._sim_unsupported()

    def sim_stop(self) -> dict:
        self._sim_unsupported()

    def sim_read_tags(self, tags: list[str]) -> dict[str, Any]:
        self._sim_unsupported()

    def sim_write_tags(self, values: dict[str, Any]) -> dict:
        self._sim_unsupported()

    def sim_scan(self, cycles: int = 1) -> dict:
        self._sim_unsupported()

    def _require_project(self) -> None:
        self._require_windows_tia()
        if self._project is None:
            raise BackendError("No project open; call tia_open_project first.")
