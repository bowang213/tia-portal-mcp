from tia_portal_mcp.compact import (
    content_hash,
    estimate_tokens,
    paginate,
    summarize_messages,
    truncate_tree,
)
from tia_portal_mcp.delta import diff_snapshots, flatten, make_node


def tree(start_state="enabled", extra=False):
    children = [
        make_node("btnStart", "Button", "启动", start_state),
        make_node("btnStop", "Button", "停止", "enabled"),
    ]
    if extra:
        children.append(make_node("dlgConfirm", "Window", "确认下载"))
    return make_node("main", "Window", "TIA Portal", children=children)


def test_first_snapshot_is_full():
    result = diff_snapshots(None, tree())
    assert result["kind"] == "full"
    assert result["node_count"] == 3


def test_delta_only_reports_changes():
    result = diff_snapshots(tree(), tree(start_state="disabled", extra=True))
    assert result["kind"] == "delta"
    assert [c["id"] for c in result["changed"]] == ["btnStart"]
    assert result["changed"][0]["state"] == "disabled"
    assert [a["id"] for a in result["added"]] == ["dlgConfirm"]
    assert result["removed"] == []
    assert result["unchanged"] == 2  # main + btnStop


def test_delta_removed_nodes():
    result = diff_snapshots(tree(extra=True), tree())
    assert result["removed"] == ["dlgConfirm"]


def test_flatten_parents():
    flat = flatten(tree())
    assert flat["btnStart"]["parent"] == "main"
    assert flat["main"]["parent"] is None


def test_estimate_tokens_orders_of_magnitude():
    assert estimate_tokens("x" * 400) == 100
    assert estimate_tokens({"a": 1}) >= 1
    # a delta payload is far cheaper than a screenshot (~1800 tokens)
    delta = diff_snapshots(tree(), tree(start_state="disabled"))
    assert estimate_tokens(delta) < 100


def test_paginate():
    page = paginate(list(range(120)), offset=100, limit=50)
    assert page["returned"] == 20
    assert page["has_more"] is False
    assert page["total"] == 120


def test_truncate_tree_collapses():
    node = {"name": "a", "children": [{"name": "b", "children": [{"name": "c"}]}]}
    out = truncate_tree(node, max_depth=1)
    assert out["children"][0]["children_collapsed"] == 1


def test_summarize_messages_caps_and_counts():
    msgs = [{"severity": "error", "message": str(i)} for i in range(80)]
    msgs.append({"severity": "info", "message": "noise"})
    out = summarize_messages(msgs, max_items=10)
    assert out["ok"] is False
    assert out["error_count"] == 80
    assert len(out["errors"]) == 10
    assert out["truncated"] is True


def test_content_hash_stable_and_short():
    assert content_hash("abc") == content_hash("abc")
    assert len(content_hash("abc")) == 12
    assert content_hash("abc") != content_hash("abd")
