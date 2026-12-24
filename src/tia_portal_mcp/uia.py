"""Semantic UI Automation fallback (Windows only).

For the parts of 博途 that Openness cannot reach (dialogs, PLCSIM panel,
wizards), the agent works like a human but *semantically*: it reads the
accessibility tree (role + name + state) instead of pixels, and acts on
named controls instead of coordinates. Combined with delta snapshots
(see delta.py), one UI step costs tens of tokens, not a screenshot.

Implemented with pywinauto's UIA backend, imported lazily. On non-Windows
every call raises a clear BackendError; the delta logic itself is pure
Python and tested with fake trees.
"""

from __future__ import annotations

import re
import sys

from .backends.base import BackendError
from .delta import Node, make_node

MAX_NODES = 400  # hard cap so a snapshot can never blow up the context


def _require_windows() -> None:
    if sys.platform != "win32":
        raise BackendError(
            "UI Automation fallback requires Windows (pywinauto/UIA). "
            "On this platform use the programmatic tools (tia_*, sim_*)."
        )


def _connect(window_title: str):
    _require_windows()
    try:
        from pywinauto import Desktop
    except ImportError as exc:
        raise BackendError(
            'pywinauto is not installed. Run: pip install "tia-portal-mcp[windows]"'
        ) from exc
    desktop = Desktop(backend="uia")
    windows = desktop.windows(title_re=f".*{re.escape(window_title)}.*")
    if not windows:
        raise BackendError(
            f"No window matching {window_title!r}. Is TIA Portal running?"
        )
    return windows[0]


def _state_of(wrapper) -> str:
    states = []
    try:
        if wrapper.is_enabled():
            states.append("enabled")
        else:
            states.append("disabled")
    except Exception:
        pass
    try:
        if wrapper.is_visible():
            states.append("visible")
    except Exception:
        pass
    return ",".join(states)


def snapshot(window_title: str = "TIA Portal", max_depth: int = 6) -> Node:
    """Compact accessibility tree of a window: role + name + state only.

    Node ids are made unique within the snapshot (``Button:OK``,
    ``Button:OK#2``, ...) so delta diffs and uia_act never confuse two
    controls that share a role+name. ``truncated: true`` on the root means
    MAX_NODES cut the tree short.
    """
    root = _connect(window_title)
    counter = {"n": 0}
    seen: dict[str, int] = {}
    truncated = {"hit": False}

    def walk(wrapper, depth: int) -> Node:
        counter["n"] += 1
        info = wrapper.element_info
        # Stable-ish id: automation id if present, else role+name.
        auto_id = getattr(info, "automation_id", "") or ""
        name = (wrapper.window_text() or "").strip()
        role = str(getattr(info, "control_type", "Unknown"))
        base_id = auto_id or f"{role}:{name}"
        seen[base_id] = seen.get(base_id, 0) + 1
        node_id = base_id if seen[base_id] == 1 else f"{base_id}#{seen[base_id]}"
        children: list[Node] = []
        if depth < max_depth:
            for child in wrapper.children():
                if counter["n"] >= MAX_NODES:
                    truncated["hit"] = True
                    break
                children.append(walk(child, depth + 1))
        return make_node(node_id, role, name, _state_of(wrapper), children or None)

    tree = walk(root, 0)
    if truncated["hit"]:
        tree["truncated"] = True
    return tree


def act(window_title: str, node_id: str, action: str, value: str | None = None) -> dict:
    """Invoke a control by semantic id: click / set_text / select / toggle."""
    root = _connect(window_title)
    target = _find(root, node_id)
    if target is None:
        raise BackendError(
            f"Control {node_id!r} not found in {window_title!r}; "
            "take a fresh uia_snapshot first."
        )
    action = action.lower()
    if action == "click":
        target.click_input()
    elif action == "set_text":
        if value is None:
            raise BackendError("set_text requires a value.")
        target.set_edit_text(value)
    elif action == "select":
        target.select()
    elif action == "toggle":
        target.toggle()
    else:
        raise BackendError(
            f"Unknown action {action!r}; use click, set_text, select, toggle."
        )
    return {"acted": node_id, "action": action}


def _find(wrapper, node_id: str):
    """Find by exact snapshot id, honoring the #N duplicate suffix."""
    base, _, suffix = node_id.rpartition("#")
    wanted = int(suffix) if base and suffix.isdigit() else 1
    if not (base and suffix.isdigit()):
        base = node_id
    matches: list = []

    def visit(item) -> None:
        info = item.element_info
        auto_id = getattr(info, "automation_id", "") or ""
        name = (item.window_text() or "").strip()
        role = str(getattr(info, "control_type", "Unknown"))
        if base in (auto_id, f"{role}:{name}", name):
            matches.append(item)
        for child in item.children():
            visit(child)

    visit(wrapper)
    if not matches:
        return None
    return matches[wanted - 1] if wanted <= len(matches) else None
