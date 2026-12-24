"""Service layer: every MCP tool's logic, testable without the MCP SDK.

Responsibilities beyond delegating to a backend:
- compact, summary-first responses (pagination, depth limits, hashes);
- safety gates: simulation is the default target, destructive operations
  need an explicit ``confirm=True``;
- audit log (JSONL) of every mutating operation;
- batch execution and dry-run planning so one model turn can do the work
  of many, and can preview a plan before touching anything;
- UIA delta snapshots (only changed nodes are returned after the first).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Callable

from . import uia
from .backends import Backend, BackendError, make_backend
from .compact import content_hash, paginate, summarize_messages, truncate_tree
from .delta import Node, diff_snapshots

MUTATING = {
    "tia_open_project", "tia_create_block", "tia_update_block",
    "tia_delete_block", "tia_save_project", "tia_close_project",
    "sim_start", "sim_stop", "sim_write_tags", "uia_act",
}


class ConfirmationRequired(BackendError):
    """Destructive operation attempted without confirm=True."""


class TiaService:
    def __init__(
        self,
        backend: Backend | None = None,
        audit_path: str | Path | None = None,
    ) -> None:
        self.backend: Backend = backend or make_backend()
        self._audit_path = Path(
            audit_path
            or os.environ.get("TIA_MCP_AUDIT_LOG")
            or Path.home() / ".tia-portal-mcp" / "audit.jsonl"
        )
        self._last_uia_snapshot: Node | None = None
        self._known_hashes: dict[str, str] = {}

    # -- audit -----------------------------------------------------------
    def _audit(self, tool: str, detail: dict) -> None:
        try:
            self._audit_path.parent.mkdir(parents=True, exist_ok=True)
            entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                     "tool": tool, **detail}
            with self._audit_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass  # auditing must never break the operation itself

    # -- status / project --------------------------------------------------
    def tia_status(self) -> dict:
        return self.backend.status()

    def tia_open_project(self, path: str) -> dict:
        result = self.backend.open_project(path)
        self._known_hashes.clear()
        self._audit("tia_open_project", {"path": path})
        return result

    def tia_close_project(self) -> dict:
        result = self.backend.close_project()
        self._audit("tia_close_project", {})
        return result

    def tia_save_project(self) -> dict:
        result = self.backend.save_project()
        self._audit("tia_save_project", {})
        return result

    def tia_project_tree(self, max_depth: int = 3) -> dict:
        return truncate_tree(self.backend.project_tree(), max_depth=max_depth)

    # -- blocks ------------------------------------------------------------
    def tia_list_blocks(self, offset: int = 0, limit: int = 50) -> dict:
        return paginate(self.backend.list_blocks(), offset=offset, limit=limit)

    def tia_get_block(self, name: str, if_hash: str | None = None) -> dict:
        """Fetch a block; pass if_hash to skip re-sending unchanged source."""
        block = self.backend.get_block(name)
        self._known_hashes[name] = block["hash"]
        if if_hash and if_hash == block["hash"]:
            return {"name": name, "hash": block["hash"], "unchanged": True}
        return block

    def tia_create_block(self, name: str, block_type: str, source: str) -> dict:
        result = self.backend.create_block(name, block_type, source)
        self._audit("tia_create_block", {"name": name, "type": block_type})
        return result

    def tia_update_block(self, name: str, source: str) -> dict:
        result = self.backend.update_block(name, source)
        self._audit("tia_update_block",
                    {"name": name, "hash": content_hash(source)})
        return result

    def tia_delete_block(self, name: str, confirm: bool = False) -> dict:
        if not confirm:
            raise ConfirmationRequired(
                f"Deleting block {name!r} is destructive. "
                "Re-call with confirm=true to proceed."
            )
        result = self.backend.delete_block(name)
        self._audit("tia_delete_block", {"name": name})
        return result

    def tia_compile(self, target: str | None = None) -> dict:
        """Errors/warnings only — never a full build log."""
        return summarize_messages(self.backend.compile(target))

    # -- simulation ----------------------------------------------------------
    def sim_start(self) -> dict:
        result = self.backend.sim_start()
        self._audit("sim_start", {})
        return result

    def sim_stop(self) -> dict:
        result = self.backend.sim_stop()
        self._audit("sim_stop", {})
        return result

    def sim_read_tags(self, tags: list[str]) -> dict:
        return {"tags": self.backend.sim_read_tags(tags)}

    def sim_write_tags(self, values: dict[str, Any]) -> dict:
        result = self.backend.sim_write_tags(values)
        self._audit("sim_write_tags", {"values": values})
        return result

    def sim_scan(self, cycles: int = 1) -> dict:
        return self.backend.sim_scan(cycles)

    # -- UI Automation fallback ---------------------------------------------
    def uia_snapshot(self, window_title: str = "TIA Portal",
                     max_depth: int = 6, full: bool = False) -> dict:
        """First call returns the compact tree; later calls return a delta."""
        tree = uia.snapshot(window_title, max_depth=max_depth)
        result = diff_snapshots(None if full else self._last_uia_snapshot, tree)
        self._last_uia_snapshot = tree
        return result

    def uia_act(self, node_id: str, action: str, value: str | None = None,
                window_title: str = "TIA Portal") -> dict:
        result = uia.act(window_title, node_id, action, value)
        self._audit("uia_act", {"node_id": node_id, "action": action})
        return result

    # -- batch & plan ---------------------------------------------------------
    def _dispatch_table(self) -> dict[str, Callable[..., dict]]:
        return {
            "tia_status": self.tia_status,
            "tia_open_project": self.tia_open_project,
            "tia_close_project": self.tia_close_project,
            "tia_save_project": self.tia_save_project,
            "tia_project_tree": self.tia_project_tree,
            "tia_list_blocks": self.tia_list_blocks,
            "tia_get_block": self.tia_get_block,
            "tia_create_block": self.tia_create_block,
            "tia_update_block": self.tia_update_block,
            "tia_delete_block": self.tia_delete_block,
            "tia_compile": self.tia_compile,
            "sim_start": self.sim_start,
            "sim_stop": self.sim_stop,
            "sim_read_tags": self.sim_read_tags,
            "sim_write_tags": self.sim_write_tags,
            "sim_scan": self.sim_scan,
            "uia_snapshot": self.uia_snapshot,
            "uia_act": self.uia_act,
        }

    def tia_plan(self, operations: list[dict]) -> dict:
        """Dry-run: validate a sequence of operations without executing.

        Each operation is {"tool": name, "args": {...}}. Returns what would
        run, which steps mutate state, and which need confirmation — so the
        agent (or the human) can review a plan in one cheap round-trip.
        """
        table = self._dispatch_table()
        steps = []
        for i, op in enumerate(operations):
            tool = op.get("tool", "")
            args = op.get("args") or {}
            problems = []
            if tool not in table:
                problems.append(f"unknown tool {tool!r}")
            if tool == "tia_delete_block" and not args.get("confirm"):
                problems.append("destructive: needs confirm=true")
            steps.append({
                "step": i + 1,
                "tool": tool,
                "mutating": tool in MUTATING,
                "problems": problems,
            })
        return {
            "dry_run": True,
            "steps": steps,
            "valid": all(not s["problems"] for s in steps),
            "mutating_steps": sum(1 for s in steps if s["mutating"]),
        }

    def tia_batch(self, operations: list[dict], dry_run: bool = False) -> dict:
        """Run several operations in one call (one model turn, many actions).

        Stops at the first failure and reports per-step results compactly.
        """
        if dry_run:
            return self.tia_plan(operations)
        table = self._dispatch_table()
        results = []
        for op in operations:
            tool = op.get("tool", "")
            args = op.get("args") or {}
            if tool not in table:
                results.append({"tool": tool, "ok": False,
                                "error": f"unknown tool {tool!r}"})
                break
            try:
                results.append({"tool": tool, "ok": True,
                                "result": table[tool](**args)})
            except Exception as exc:  # report, do not crash the batch
                results.append({"tool": tool, "ok": False, "error": str(exc)})
                break
        return {
            "executed": len(results),
            "succeeded": sum(1 for r in results if r["ok"]),
            "results": results,
        }
