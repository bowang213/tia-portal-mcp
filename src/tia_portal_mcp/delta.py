"""Semantic UI snapshot deltas (pure Python, fully testable).

Instead of a screenshot per step (thousands of vision tokens, brittle pixel
coordinates), the agent receives a compact accessibility tree: role + name +
state per node. After the first snapshot, only the *delta* is sent: nodes
added, removed, or changed since the previous snapshot, keyed by stable ids.
A typical dialog interaction changes a handful of nodes, so a step costs
tens of tokens instead of thousands.
"""

from __future__ import annotations

from typing import Any

# A node is a plain dict: {"id", "role", "name", "state", "children": [...]}
Node = dict[str, Any]


def make_node(node_id: str, role: str, name: str = "", state: str = "",
              children: list[Node] | None = None) -> Node:
    node: Node = {"id": node_id, "role": role, "name": name}
    if state:
        node["state"] = state
    if children:
        node["children"] = children
    return node


def flatten(root: Node) -> dict[str, dict]:
    """Flatten a tree to {id: {role, name, state, parent}} for diffing.

    Duplicate ids are common in real UIA trees (two "OK" buttons share the
    fallback id ``Button:OK``). Later occurrences are disambiguated with a
    ``#2``/``#3`` suffix in document order so no node is silently lost;
    the suffix is stable as long as the duplicate set is stable.
    """
    flat: dict[str, dict] = {}
    seen: dict[str, int] = {}

    def walk(node: Node, parent: str | None) -> None:
        base_id = node["id"]
        seen[base_id] = seen.get(base_id, 0) + 1
        node_id = base_id if seen[base_id] == 1 else f"{base_id}#{seen[base_id]}"
        flat[node_id] = {
            "role": node.get("role", ""),
            "name": node.get("name", ""),
            "state": node.get("state", ""),
            "parent": parent,
        }
        for child in node.get("children") or []:
            walk(child, node_id)

    walk(root, None)
    return flat


def diff_snapshots(old: Node | None, new: Node) -> dict:
    """Delta between two snapshots. ``old=None`` means first snapshot."""
    new_flat = flatten(new)
    if old is None:
        return {
            "kind": "full",
            "node_count": len(new_flat),
            "tree": new,
        }
    old_flat = flatten(old)
    added = [
        {"id": nid, **new_flat[nid]}
        for nid in new_flat.keys() - old_flat.keys()
    ]
    removed = sorted(old_flat.keys() - new_flat.keys())
    changed = []
    for nid in sorted(new_flat.keys() & old_flat.keys()):
        if new_flat[nid] != old_flat[nid]:
            delta = {
                k: new_flat[nid][k]
                for k in new_flat[nid]
                if new_flat[nid][k] != old_flat[nid][k]
            }
            changed.append({"id": nid, **delta})
    return {
        "kind": "delta",
        "node_count": len(new_flat),
        "added": added,
        "removed": removed,
        "changed": changed,
        "unchanged": len(new_flat) - len(added) - len(changed),
    }
