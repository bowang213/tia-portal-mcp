"""MCP server entry point (stdio transport, official `mcp` Python SDK).

All tool logic lives in service.py so it stays testable without the SDK.
Run with:  tia-portal-mcp        (or: python -m tia_portal_mcp)
Backend selection: TIA_MCP_BACKEND=mock|openness|auto (default auto).
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from .backends.base import BackendError
from .service import TiaService


def _compact(payload: dict) -> str:
    """Serialize tool results as compact JSON.

    Returning a dict makes the SDK pretty-print with indent=2, inflating
    every response by roughly a quarter — the opposite of this project's
    purpose. Clients parse the text content as JSON either way.
    """
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _tool_error(message: str) -> Exception:
    """SDK ToolError: message reaches the client verbatim on 1.x and 2.x.

    Plain exceptions are masked as "Error executing tool X" by SDK 2.x,
    which would hide actionable errors (unknown block, confirm gate).
    """
    for module in ("mcp.server.fastmcp.exceptions",
                   "mcp.server.mcpserver.exceptions"):
        try:
            import importlib

            return importlib.import_module(module).ToolError(message)
        except ImportError:
            continue
    return BackendError(message)


def _server_class():
    """FastMCP on mcp SDK 1.x, renamed MCPServer on 2.x; support both."""
    try:
        from mcp.server.fastmcp import FastMCP

        return FastMCP
    except ImportError:
        pass
    try:
        from mcp.server.mcpserver import MCPServer

        return MCPServer
    except ImportError as exc:
        raise SystemExit(
            "The 'mcp' SDK is not installed (or is an unsupported version). "
            "Run: pip install tia-portal-mcp"
        ) from exc


def build_server(service: TiaService | None = None):
    svc = service or TiaService()
    mcp = _server_class()("tia-portal-mcp")
    # structured_output=False: tools return compact JSON text; without this
    # the SDK also emits a structuredContent copy, doubling the payload.
    try:
        tool = mcp.tool(structured_output=False)
    except TypeError:  # very old SDK without the parameter
        tool = mcp.tool()

    def run(fn, *args):
        try:
            return _compact(fn(*args))
        except BackendError as exc:
            raise _tool_error(str(exc)) from exc

    @tool
    def tia_status() -> str:
        """Backend, TIA install, open project, simulation state."""
        return run(svc.tia_status)

    @tool
    def tia_open_project(path: str) -> str:
        """Open a TIA Portal project (.ap19/.ap20) by path."""
        return run(svc.tia_open_project, path)

    @tool
    def tia_project_tree(max_depth: int = 3) -> str:
        """Compact project tree (depth-limited, collapsed counts)."""
        return run(svc.tia_project_tree, max_depth)

    @tool
    def tia_list_blocks(offset: int = 0, limit: int = 50) -> str:
        """List program blocks with type and content hash (paginated)."""
        return run(svc.tia_list_blocks, offset, limit)

    @tool
    def tia_get_block(name: str, if_hash: str | None = None,
                      offset: int = 0, max_chars: int = 24000) -> str:
        """Get a block's SCL source (paginated); if_hash skips unchanged."""
        return run(svc.tia_get_block, name, if_hash, offset, max_chars)

    @tool
    def tia_create_block(name: str, block_type: str, source: str) -> str:
        """Create an OB/FB/FC/DB block from SCL source."""
        return run(svc.tia_create_block, name, block_type, source)

    @tool
    def tia_update_block(name: str, source: str) -> str:
        """Replace a block's SCL source."""
        return run(svc.tia_update_block, name, source)

    @tool
    def tia_delete_block(name: str, confirm: bool = False) -> str:
        """Delete a block. Destructive: requires confirm=true."""
        return run(svc.tia_delete_block, name, confirm)

    @tool
    def tia_compile(target: str | None = None) -> str:
        """Compile; returns errors/warnings only, never a full log."""
        return run(svc.tia_compile, target)

    @tool
    def tia_save_project() -> str:
        """Save the open project."""
        return run(svc.tia_save_project)

    @tool
    def tia_close_project() -> str:
        """Close the open project."""
        return run(svc.tia_close_project)

    @tool
    def sim_start() -> str:
        """Start simulation (PLCSIM). Simulation is the default target."""
        return run(svc.sim_start)

    @tool
    def sim_stop() -> str:
        """Stop simulation."""
        return run(svc.sim_stop)

    @tool
    def sim_read_tags(tags: list[str]) -> str:
        """Read simulation tag values."""
        return run(svc.sim_read_tags, tags)

    @tool
    def sim_write_tags(values: dict[str, Any]) -> str:
        """Write simulation input tags (outputs are driven by the scan)."""
        return run(svc.sim_write_tags, values)

    @tool
    def sim_scan(cycles: int = 1) -> str:
        """Run N PLC scan cycles and return resulting tag values."""
        return run(svc.sim_scan, cycles)

    @tool
    def uia_snapshot(window_title: str = "TIA Portal", max_depth: int = 6,
                     full: bool = False) -> str:
        """Semantic UI tree; after the first call returns only the delta."""
        return run(svc.uia_snapshot, window_title, max_depth, full)

    @tool
    def uia_act(node_id: str, action: str, value: str | None = None,
                window_title: str = "TIA Portal") -> str:
        """Act on a UI control by semantic id (click/set_text/select/toggle)."""
        return run(svc.uia_act, node_id, action, value, window_title)

    @tool
    def tia_batch(operations: list[dict], dry_run: bool = False) -> str:
        """Run several operations in one call; stops at first failure."""
        return run(svc.tia_batch, operations, dry_run)

    @tool
    def tia_plan(operations: list[dict]) -> str:
        """Dry-run a sequence of operations without executing anything."""
        return run(svc.tia_plan, operations)

    return mcp


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="tia-portal-mcp",
        description="Token-efficient MCP server for Siemens TIA Portal.")
    parser.add_argument("--mock", action="store_true",
                        help="use the in-memory mock backend (no TIA Portal)")
    parser.add_argument("--backend", choices=("mock", "openness", "auto"),
                        help="backend selection (default: TIA_MCP_BACKEND or auto)")
    parser.add_argument("--version", action="store_true",
                        help="print version and exit")
    args = parser.parse_args(argv)
    if args.version:
        from . import __version__

        print(f"tia-portal-mcp {__version__}")
        return
    backend = None
    if args.mock or args.backend:
        from .backends import make_backend

        backend = make_backend("mock" if args.mock else args.backend)
    build_server(TiaService(backend=backend)).run(transport="stdio")


if __name__ == "__main__":
    main()
