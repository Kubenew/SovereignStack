"""
Security isolation, principal ownership, and anti-theater ordering tests for MCP.
"""

import pytest
from integrations.mcp.contracts import CoreEngineOASAAdapter
from integrations.mcp.client import GovernedMCPClient
from integrations.mcp.server import (
    evaluate_action,
    execute_action,
    get_action,
    get_provenance,
    set_current_principal,
    set_oasa_service,
    oasa_discover,
    oasa_evaluate_action,
)


def test_client_token_consumption_before_handler_dispatch():
    """
    Critical Anti-Theater Test:
    Proves that token consumption happens BEFORE the third-party handler is dispatched.
    If token consumption fails, the handler is NEVER called (call_count == 0).
    """
    adapter = CoreEngineOASAAdapter()
    client = GovernedMCPClient(oasa_service=adapter, principal="agent://bot-1")

    call_tracker = {"calls": 0}

    def risky_tool(param: str):
        call_tracker["calls"] += 1
        return {"result": f"executed with {param}"}

    client.register_tool(
        "risky_tool",
        risky_tool,
        capability_id="infrastructure.vm.restart",
        target_uri="morpheus://vm/staging-web-01",
    )

    # First call succeeds
    res1 = client.call_tool("risky_tool", arguments={"param": "v1"})
    assert res1["status"] == "SUCCESS"
    assert call_tracker["calls"] == 1

    # Now simulate token consumption failure by tampering begin_execution
    class FailingBeginAdapter(CoreEngineOASAAdapter):
        def begin_execution(self, *args, **kwargs):
            return {"allowed": False, "status": "FAIL", "error": "TOKEN_REPLAY_DETECTED"}

    client_failing = GovernedMCPClient(oasa_service=FailingBeginAdapter(), principal="agent://bot-1")
    client_failing.register_tool(
        "risky_tool",
        risky_tool,
        capability_id="infrastructure.vm.restart",
        target_uri="morpheus://vm/staging-web-01",
    )

    res2 = client_failing.call_tool("risky_tool", arguments={"param": "v2"})
    assert res2["status"] == "DENIED"
    assert res2["decision"] == "DENY"
    assert "TOKEN_REPLAY_DETECTED" in res2["reason"]

    # CRITICAL CHECK: Handler was NEVER called!
    assert call_tracker["calls"] == 1


def test_principal_ownership_isolation():
    """
    Cross-principal access control:
    Agent B cannot access or inspect actions/provenance executed by Agent A.
    """
    adapter = CoreEngineOASAAdapter()
    set_oasa_service(adapter)

    # Agent A executes an action
    set_current_principal("agent://alice-agent")
    eval_a = evaluate_action(
        capability_id="infrastructure.vm.restart",
        target_uri="morpheus://vm/staging-web-01",
    )
    action_id_a = eval_a["action_id"]
    token_id_a = eval_a["token_id"]

    exec_a = execute_action(
        action_id=action_id_a,
        token_id=token_id_a,
        target_uri="morpheus://vm/staging-web-01",
    )
    assert exec_a["status"] == "SUCCESS"

    # Agent A can retrieve its own action
    act_a = get_action(action_id_a)
    assert act_a["status"] == "SUCCESS"
    prov_a = get_provenance(action_id_a)
    assert prov_a["status"] == "SUCCESS"

    # Agent B attempts to access Agent A's action
    set_current_principal("agent://bob-agent")
    act_b = get_action(action_id_a)
    assert act_b["status"] == "NOT_FOUND"

    prov_b = get_provenance(action_id_a)
    assert prov_b["status"] == "NOT_FOUND"

    # Auditor role CAN access Agent A's action
    set_current_principal("human://security-officer")
    act_auditor = get_action(action_id_a)
    assert act_auditor["status"] == "SUCCESS"


def test_production_mode_refuses_unconfigured_live_execution():
    """
    Production / live backend mode must refuse to start without verified credentials.
    Prevents silent fallback to fixtures under misleading configuration names.
    """
    with pytest.raises(RuntimeError, match="Refusing to start in unverified live mode"):
        CoreEngineOASAAdapter(execution_mode="live")


def test_durable_human_approval_workflow():
    """Verify human approval creation, role validation, and approval decision."""
    adapter = CoreEngineOASAAdapter()

    req = adapter.request_human_approval(
        principal="agent://autonomous-agent",
        action_id="act-sensitive-001",
        justification="Requested production database resize",
    )
    assert req["status"] == "PENDING_REVIEW"
    assert "request_id" in req

    # Machine/agent cannot approve
    bad_appr = adapter.approve_human_action(
        approver_principal="agent://rogue-agent",
        action_id="act-sensitive-001",
        decision="ALLOW",
    )
    assert bad_appr["status"] == "FAIL"
    assert "must be an authenticated human identity" in bad_appr["error"]

    # Valid human approver
    good_appr = adapter.approve_human_action(
        approver_principal="human://alice-admin",
        action_id="act-sensitive-001",
        decision="ALLOW",
    )
    assert good_appr["status"] == "APPROVED"
    assert good_appr["approver"] == "human://alice-admin"


def test_tool_alias_invocation():
    """Verify oasa_* tool aliases resolve correctly."""
    adapter = CoreEngineOASAAdapter()
    set_oasa_service(adapter)
    set_current_principal("agent://test-agent")

    disc = oasa_discover("morpheus://vm/*")
    assert disc["status"] == "SUCCESS"
    assert len(disc["targets"]) > 0

    eval_res = oasa_evaluate_action(
        capability_id="infrastructure.vm.restart",
        target_uri="morpheus://vm/staging-web-01",
    )
    assert eval_res["decision"] == "ALLOW"

