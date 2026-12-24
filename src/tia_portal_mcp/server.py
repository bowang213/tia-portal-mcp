"""MCP server entry point (stdio transport, official `mcp` Python SDK).

All tool logic lives in service.py so it stays testable without the SDK.
Run with:  tia-portal-mcp        (or: python -m tia_portal_mcp)
Backend selection: TIA_MCP_BACKEND=mock|openness|auto (default auto).
"""

from __future__ import annotations

import sys
from typing import Any

from .service import TiaService


def build_server(service: TiaService | None = None):
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise SystemExit(
            "The 'mcp' SDK is not installed. Run: pip install tia-portal-mcp"
        ) from exc

    svc = service or TiaService()
    mcp = FastMCP("tia-portal-mcp")

    @mcp.tool()
    def tia_status() -> dict:
        """Backend, TIA install, open project, simulation state."""
        return svc.tia_status()

    @mcp.tool()
    def tia_open_project(path: str) -> dict:
        """Open a TIA Portal project (.ap19/.ap20) by path."""
        return svc.tia_open_project(path)

    @mcp.tool()
    def tia_project_tree(max_depth: int = 3) -> dict:
        """Compact project tree (depth-limited, collapsed counts)."""
        return svc.tia_project_tree(max_depth)

    @mcp.tool()
    def tia_list_blocks(offset: int = 0, limit: int = 50) -> dict:
        """List program blocks with type and content hash (paginated)."""
        return svc.tia_list_blocks(offset, limit)

    @mcp.tool()
    def tia_get_block(name: str, if_hash: str | None = None) -> dict:
        """Get a block's SCL source; pass if_hash to skip unchanged source."""
        return svc.tia_get_block(name, if_hash)

    @mcp.tool()
    def tia_create_block(name: str, block_type: str, source: str) -> dict:
        """Create an OB/FB/FC/DB block from SCL source."""
        return svc.tia_create_block(name, block_type, source)

    @mcp.tool()
    def tia_update_block(name: str, source: str) -> dict:
        """Replace a block's SCL source."""
        return svc.tia_update_block(name, source)

    @mcp.tool()
    def tia_delete_block(name: str, confirm: bool = False) -> dict:
        """Delete a block. Destructive: requires confirm=true."""
        return svc.tia_delete_block(name, confirm)

    @mcp.tool()
    def tia_compile(target: str | None = None) -> dict:
        """Compile; returns errors/warnings only, never a full log."""
        return svc.tia_compile(target)

    @mcp.tool()
    def tia_save_project() -> dict:
        """Save the open project."""
        return svc.tia_save_project()

    @mcp.tool()
    def tia_close_project() -> dict:
        """Close the open project."""
        return svc.tia_close_project()

    @mcp.tool()
    def sim_start() -> dict:
        """Start simulation (PLCSIM). Simulation is the default target."""
        return svc.sim_start()

    @mcp.tool()
    def sim_stop() -> dict:
        """Stop simulation."""
        return svc.sim_stop()

    @mcp.tool()
    def sim_read_tags(tags: list[str]) -> dict:
        """Read simulation tag values."""
        return svc.sim_read_tags(tags)

    @mcp.tool()
    def sim_write_tags(values: dict[str, Any]) -> dict:
        """Write simulation input tags (outputs are driven by the scan)."""
        return svc.sim_write_tags(values)

    @mcp.tool()
    def sim_scan(cycles: int = 1) -> dict:
        """Run N PLC scan cycles and return resulting tag values."""
        return svc.sim_scan(cycles)

    @mcp.tool()
    def uia_snapshot(window_title: str = "TIA Portal", max_depth: int = 6,
                     full: bool = False) -> dict:
        """Semantic UI tree; after the first call returns only the delta."""
        return svc.uia_snapshot(window_title, max_depth, full)

    @mcp.tool()
    def uia_act(node_id: str, action: str, value: str | None = None,
                window_title: str = "TIA Portal") -> dict:
        """Act on a UI control by semantic id (click/set_text/select/toggle)."""
        return svc.uia_act(node_id, action, value, window_title)

    @mcp.tool()
    def tia_batch(operations: list[dict], dry_run: bool = False) -> dict:
        """Run several operations in one call; stops at first failure."""
        return svc.tia_batch(operations, dry_run)

    @mcp.tool()
    def tia_plan(operations: list[dict]) -> dict:
        """Dry-run a sequence of operations without executing anything."""
        return svc.tia_plan(operations)

    return mcp


def main() -> None:
    backend = None
    if "--mock" in sys.argv:
        from .backends import MockBackend

        backend = MockBackend()
    build_server(TiaService(backend=backend)).run(transport="stdio")


if __name__ == "__main__":
    main()
