import pytest

from tia_portal_mcp.backends import MockBackend
from tia_portal_mcp.backends.base import BackendError
from tia_portal_mcp.service import TiaService


@pytest.fixture()
def svc(tmp_path):
    service = TiaService(backend=MockBackend(),
                         audit_path=tmp_path / "audit.jsonl")
    service.tia_open_project("Motor.ap19")
    service.sim_start()
    return service


def test_seal_in_holds_after_start_released(svc):
    svc.sim_write_tags({"StartPB": True})
    assert svc.sim_scan(1)["tags"]["MotorRun"] is True
    svc.sim_write_tags({"StartPB": False})
    # 自锁: motor keeps running after the momentary button is released
    assert svc.sim_scan(10)["tags"]["MotorRun"] is True


def test_stop_breaks_seal_in(svc):
    svc.sim_write_tags({"StartPB": True})
    svc.sim_scan(1)
    svc.sim_write_tags({"StartPB": False, "StopPB": True})
    assert svc.sim_scan(1)["tags"]["MotorRun"] is False
    svc.sim_write_tags({"StopPB": False})
    assert svc.sim_scan(1)["tags"]["MotorRun"] is False  # stays off


def test_estop_and_overload_trip(svc):
    svc.sim_write_tags({"StartPB": True})
    svc.sim_scan(1)
    svc.sim_write_tags({"StartPB": False, "EStopOK": False})
    tags = svc.sim_scan(1)["tags"]
    assert tags["MotorRun"] is False
    assert tags["FaultLamp"] is True


def test_run_seconds_accumulate(svc):
    svc.sim_write_tags({"StartPB": True})
    tags = svc.sim_scan(30)["tags"]
    assert tags["RunSeconds"] >= 2


def test_cannot_force_outputs_or_unknown_tags(svc):
    with pytest.raises(BackendError):
        svc.sim_write_tags({"MotorRun": True})
    with pytest.raises(BackendError):
        svc.sim_read_tags(["NoSuchTag"])


def test_scan_requires_running_sim(tmp_path):
    service = TiaService(backend=MockBackend(),
                         audit_path=tmp_path / "audit.jsonl")
    service.tia_open_project("Motor.ap19")
    with pytest.raises(BackendError):
        service.sim_scan(1)


def test_sim_start_blocked_by_compile_errors(tmp_path):
    service = TiaService(backend=MockBackend(),
                         audit_path=tmp_path / "audit.jsonl")
    service.tia_open_project("Motor.ap19")
    service.tia_create_block("FB_Bad", "FB", "FUNCTION_BLOCK \"FB_Bad\"\nBEGIN\n")
    with pytest.raises(BackendError):
        service.sim_start()
