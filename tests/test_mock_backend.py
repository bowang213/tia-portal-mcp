import pytest

from tia_portal_mcp.backends import MockBackend
from tia_portal_mcp.backends.base import BackendError
from tia_portal_mcp.service import ConfirmationRequired, TiaService

GOOD_FB = """\
FUNCTION_BLOCK "FB_Demo"
BEGIN
    #Run := #Start;
END_FUNCTION_BLOCK
"""

BAD_FB = """\
FUNCTION_BLOCK "FB_Broken"
BEGIN
    #Run := #Start
"""


@pytest.fixture()
def svc(tmp_path):
    service = TiaService(backend=MockBackend(),
                         audit_path=tmp_path / "audit.jsonl")
    service.tia_open_project("Demo.ap19")
    return service


def test_open_project_has_main_ob(svc):
    blocks = svc.tia_list_blocks()["items"]
    assert [b["name"] for b in blocks] == ["Main"]
    assert blocks[0]["type"] == "OB"
    assert blocks[0]["hash"]


def test_block_crud_and_hash_skip(svc):
    svc.tia_create_block("FB_Demo", "FB", GOOD_FB)
    got = svc.tia_get_block("FB_Demo")
    assert "FUNCTION_BLOCK" in got["source"]
    # unchanged source is not re-sent when the client passes its hash
    again = svc.tia_get_block("FB_Demo", if_hash=got["hash"])
    assert again == {"name": "FB_Demo", "hash": got["hash"], "unchanged": True}

    updated = svc.tia_update_block("FB_Demo", GOOD_FB.replace("#Start", "#Stop"))
    assert updated["hash"] != got["hash"]

    with pytest.raises(BackendError):
        svc.tia_create_block("FB_Demo", "FB", GOOD_FB)  # duplicate
    with pytest.raises(BackendError):
        svc.tia_get_block("Nope")


def test_compile_reports_errors_only(svc):
    svc.tia_create_block("FB_Broken", "FB", BAD_FB)
    result = svc.tia_compile()
    assert result["ok"] is False
    messages = " ".join(e["message"] for e in result["errors"])
    assert "END_FUNCTION_BLOCK" in messages
    assert "missing ';'" in messages


def test_compile_clean_project(svc):
    svc.tia_create_block("FB_Demo", "FB", GOOD_FB)
    result = svc.tia_compile()
    assert result["ok"] is True
    assert result["error_count"] == 0


def test_delete_requires_confirm(svc):
    svc.tia_create_block("FB_Demo", "FB", GOOD_FB)
    with pytest.raises(ConfirmationRequired):
        svc.tia_delete_block("FB_Demo")
    assert svc.tia_delete_block("FB_Demo", confirm=True) == {"deleted": "FB_Demo"}


def test_project_tree_depth_limit(svc):
    tree = svc.tia_project_tree(max_depth=1)
    device = tree["children"][0]
    assert "children_collapsed" in device


def test_audit_log_written(svc, tmp_path):
    svc.tia_create_block("FB_Demo", "FB", GOOD_FB)
    lines = (tmp_path / "audit.jsonl").read_text(encoding="utf-8").splitlines()
    assert any("tia_create_block" in line for line in lines)
    assert any("tia_open_project" in line for line in lines)
