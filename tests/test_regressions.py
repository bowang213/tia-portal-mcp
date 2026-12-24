"""Regression tests for bugs found by probing beyond the original suite."""
import pytest

from tia_portal_mcp.backends import MockBackend
from tia_portal_mcp.backends.base import BackendError
from tia_portal_mcp.delta import diff_snapshots, flatten, make_node
from tia_portal_mcp.scl import check_scl
from tia_portal_mcp.service import ConfirmationRequired, TiaService

FB = 'FUNCTION_BLOCK "X"\nBEGIN\n{body}\nEND_FUNCTION_BLOCK\n'


@pytest.fixture()
def svc(tmp_path):
    service = TiaService(backend=MockBackend(),
                         audit_path=tmp_path / "audit.jsonl")
    service.tia_open_project("Demo.ap19")
    return service


# -- SCL lexer ------------------------------------------------------------

def errors(source, block_type="FB"):
    return [m["message"] for m in check_scl("X", block_type, source)
            if m["severity"] == "error"]


@pytest.mark.parametrize("body", [
    " #a := #b +\n       #c;",                       # multi-line assignment
    " #Run := #Start AND\n         #Enable;",        # continuation keyword
    " FOR #i := 1 TO 10 DO\n  #s := #s + #i;\n END_FOR;",  # FOR header
    ' "Motor_DB"(Start := TRUE,\n             Stop := FALSE);',  # call args
    " #r := FC_Calc(a := 1,\n               b := 2);",
    " (* outer (* inner *) IF #x THEN *)\n #a := 1;",  # nested comment
    " // (* not a block comment\n #a := 1;",          # (* in line comment
    " #s := '(* // ';",                               # markers in string
    " #s := 'it''s ; ok';",                           # escaped quote
])
def test_scl_no_false_positives(body):
    assert errors(FB.format(body=body)) == []


def test_scl_unterminated_string_detected():
    assert any("Unterminated string" in m
               for m in errors(FB.format(body=" #s := 'abc;")))


def test_scl_stray_end_if_detected():
    assert any("stray END_IF" in m
               for m in errors(FB.format(body=" #a := 1;\n END_IF;")))


def test_scl_missing_semicolon_still_detected():
    assert any("missing ';'" in m
               for m in errors(FB.format(body=" #a := 1\n #b := 2;")))


# -- delta duplicate ids ----------------------------------------------------

def test_delta_duplicate_ids_not_lost():
    tree = make_node("main", "Window", "TIA", children=[
        make_node("Button:OK", "Button", "OK"),
        make_node("Button:OK", "Button", "OK", "disabled"),
    ])
    assert len(flatten(tree)) == 3
    result = diff_snapshots(None, tree)
    assert result["node_count"] == 3
    changed = make_node("main", "Window", "TIA", children=[
        make_node("Button:OK", "Button", "OK"),
        make_node("Button:OK", "Button", "OK", "enabled"),
    ])
    delta = diff_snapshots(tree, changed)
    assert [c["id"] for c in delta["changed"]] == ["Button:OK#2"]


# -- service validation -----------------------------------------------------

def test_plan_validates_args(svc):
    plan = svc.tia_plan([
        {"tool": "tia_create_block", "args": {"name": "FB_X"}},
        {"tool": "tia_get_block", "args": {"wrong": 1}},
        "not-a-dict",
    ])
    assert plan["valid"] is False
    assert all(step["problems"] for step in plan["steps"])


def test_batch_bad_op_reports_not_crashes(svc):
    result = svc.tia_batch(["tia_compile",
                            {"tool": "tia_compile", "args": {}}])
    assert result["executed"] == 1
    assert result["remaining"] == 1
    assert result["results"][0]["ok"] is False


def test_delete_confirm_must_be_true(svc):
    for bad in ("yes", 1, "true"):
        with pytest.raises(ConfirmationRequired):
            svc.tia_delete_block("Main", confirm=bad)


def test_get_block_paginates_huge_source(svc):
    big = FB.format(body="\n".join(f" #v{i} := {i};" for i in range(5000)))
    svc.tia_create_block("FB_Big", "FB", big)
    page = svc.tia_get_block("FB_Big")
    assert page["truncated"] is True
    assert len(page["source"]) == svc.DEFAULT_MAX_SOURCE_CHARS
    chunks = [page["source"]]
    while page["truncated"]:
        page = svc.tia_get_block("FB_Big", offset=page["next_offset"])
        chunks.append(page["source"])
    assert "".join(chunks) == big


# -- mock backend -----------------------------------------------------------

def test_partial_compile_does_not_mask_errors(svc):
    svc.tia_create_block("FB_Bad", "FB", 'FUNCTION_BLOCK "FB_Bad"\nBEGIN\n')
    assert svc.tia_compile("Main")["ok"] is True
    with pytest.raises(BackendError, match="compile errors"):
        svc.sim_start()


def test_sim_write_type_validation(svc):
    svc.sim_start()
    with pytest.raises(BackendError, match="expects bool"):
        svc.sim_write_tags({"StartPB": "yes"})
    with pytest.raises(BackendError, match="expects bool"):
        svc.sim_write_tags({"StartPB": 1})


@pytest.mark.parametrize("cycles", [0, -5, "3", True, 1.5])
def test_sim_scan_cycles_validation(svc, cycles):
    svc.sim_start()
    with pytest.raises(BackendError, match="positive integer"):
        svc.sim_scan(cycles)


def test_run_seconds_counts_run_scans_only(svc):
    svc.sim_start()
    svc.sim_scan(9)  # idle scans must not bank run time
    svc.sim_write_tags({"StartPB": True})
    tags = svc.sim_scan(9)["tags"]
    assert tags["MotorRun"] is True
    assert tags["RunSeconds"] == 0  # 9 run scans < 1 s
    assert svc.sim_scan(1)["tags"]["RunSeconds"] == 1


def test_invalid_block_name_and_path(svc, tmp_path):
    with pytest.raises(BackendError, match="Invalid block name"):
        svc.tia_create_block("", "FB", FB.format(body=" #a := 1;"))
    with pytest.raises(BackendError, match="Invalid block name"):
        svc.tia_create_block("a/b", "FB", FB.format(body=" #a := 1;"))
    fresh = TiaService(backend=MockBackend(),
                       audit_path=tmp_path / "a2.jsonl")
    with pytest.raises(BackendError, match="non-empty"):
        fresh.tia_open_project("")


# -- server wiring (SDK optional) -------------------------------------------

def test_server_builds_when_sdk_present():
    pytest.importorskip("mcp")
    from tia_portal_mcp.server import _compact, build_server

    server = build_server(TiaService(backend=MockBackend(),
                                     audit_path="/tmp/test-audit.jsonl"))
    assert server is not None
    assert _compact({"a": 1, "b": "博途"}) == '{"a":1,"b":"博途"}'
