import sys

import pytest

from tia_portal_mcp.backends import MockBackend
from tia_portal_mcp.backends.base import BackendError
from tia_portal_mcp.backends.openness import OpennessBackend, detect_tia_install
from tia_portal_mcp.service import TiaService


@pytest.fixture()
def svc(tmp_path):
    service = TiaService(backend=MockBackend(),
                         audit_path=tmp_path / "audit.jsonl")
    service.tia_open_project("Demo.ap19")
    return service


def test_plan_is_dry_run_and_flags_destructive(svc):
    plan = svc.tia_plan([
        {"tool": "tia_create_block",
         "args": {"name": "FB_X", "block_type": "FB", "source": "..."}},
        {"tool": "tia_delete_block", "args": {"name": "Main"}},
        {"tool": "no_such_tool", "args": {}},
    ])
    assert plan["dry_run"] is True
    assert plan["valid"] is False
    assert plan["mutating_steps"] == 2
    assert "confirm" in plan["steps"][1]["problems"][0]
    # nothing actually executed
    assert [b["name"] for b in svc.tia_list_blocks()["items"]] == ["Main"]


def test_batch_runs_until_first_failure(svc):
    result = svc.tia_batch([
        {"tool": "tia_compile", "args": {}},
        {"tool": "tia_get_block", "args": {"name": "Ghost"}},
        {"tool": "tia_compile", "args": {}},
    ])
    assert result["executed"] == 2
    assert result["succeeded"] == 1
    assert result["results"][1]["ok"] is False


def test_batch_dry_run_delegates_to_plan(svc):
    result = svc.tia_batch([{"tool": "tia_compile", "args": {}}], dry_run=True)
    assert result["dry_run"] is True


def test_status_defaults_to_simulation(svc):
    status = svc.tia_status()
    assert status["target"] == "simulation"
    assert status["backend"] == "mock"


def test_openness_backend_fails_clearly_without_tia():
    backend = OpennessBackend()
    status = backend.status()  # status must never crash
    assert status["backend"] == "openness"
    if sys.platform != "win32":
        assert detect_tia_install() is None
        with pytest.raises(BackendError, match="Windows"):
            backend.open_project("Demo.ap19")


def test_uia_unsupported_off_windows(svc):
    if sys.platform != "win32":
        with pytest.raises(BackendError, match="Windows"):
            svc.uia_snapshot()
