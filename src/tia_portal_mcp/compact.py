"""Compact-response helpers: the token-saving layer.

Design rules enforced here and in the service layer:
- summary first, detail on demand;
- compile returns errors/warnings only, never a full build log;
- lists are paginated, trees are depth-limited;
- unchanged content is referenced by hash instead of being re-sent.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable, Sequence


def content_hash(text: str) -> str:
    """Short stable hash so clients can skip re-reading unchanged blocks."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def estimate_tokens(payload: Any) -> int:
    """Rough token estimate (~4 chars/token for code/JSON, ~1.5 for CJK).

    Good enough for comparing payload strategies, not for billing.
    """
    if not isinstance(payload, str):
        payload = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    cjk = sum(1 for ch in payload if "\u4e00" <= ch <= "\u9fff")
    other = len(payload) - cjk
    return max(1, round(other / 4 + cjk / 1.5))


def paginate(items: Sequence[Any], offset: int = 0, limit: int = 50) -> dict:
    offset = max(0, offset)
    limit = max(1, min(limit, 500))
    page = list(items[offset : offset + limit])
    return {
        "items": page,
        "total": len(items),
        "offset": offset,
        "returned": len(page),
        "has_more": offset + len(page) < len(items),
    }


def truncate_tree(node: dict, max_depth: int, _depth: int = 0) -> dict:
    """Depth-limit a project tree; collapsed nodes report child counts."""
    out = {k: v for k, v in node.items() if k != "children"}
    children = node.get("children") or []
    if children and _depth < max_depth:
        out["children"] = [truncate_tree(c, max_depth, _depth + 1) for c in children]
    elif children:
        out["children_collapsed"] = len(children)
    return out


def summarize_messages(messages: Iterable[dict], max_items: int = 50) -> dict:
    """Compile output: counts + errors/warnings only, capped."""
    errors = [m for m in messages if m.get("severity") == "error"]
    warnings = [m for m in messages if m.get("severity") == "warning"]
    return {
        "ok": not errors,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "info_count": sum(1 for m in messages
                          if m.get("severity") not in ("error", "warning")),
        "errors": errors[:max_items],
        "warnings": warnings[:max_items],
        "truncated": len(errors) > max_items or len(warnings) > max_items,
    }
