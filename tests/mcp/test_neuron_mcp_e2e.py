"""
End-to-End Integration Tests: AWS Neuron Accelerator as Governed MCP Tool
Verifies the full OASA Golden Path (DISCOVER -> AUTHORIZE -> EXECUTE -> RECORD -> VERIFY)
across both the MCP Server (`NeuronAdapter` via `CoreEngineOASAAdapter`) and
`GovernedMCPClient` wrapping `NeuronBackend.infer` with Ed25519 provenance chains.
"""

import copy
import pytest

from conformance.core_engine import CoreEngine
from integrations.accelerators.aws_neuron import (
    NeuronAdapter,
    NeuronBackend,
    NeuronConfig,
)
from integrations.mcp import server
from integrations.mcp.client import GovernedMCPClient
from integrations.mcp.contracts import CoreEngineOASAAdapter


@pytest.fixture
def neuron_mcp_env():
    """Configure MCP server with CoreEngine + NeuronAdapter in fixture mode."""
    engine = CoreEngine()
    neuron_adapter = NeuronAdapter(execution_mode="fixture")
    engine.register_adapter(neuron_adapter.SCHEME, neuron_adapter)
    adapter = CoreEngineOASAAdapter(core_engine=engine, execution_mode="fixture")
    server.set_oasa_service(adapter)
    server.set_current_principal("agent://support-bot")
    yield engine, neuron_adapter, adapter
    server.set_current_principal(None)


def test_mcp_server_status_includes_neuron_scheme(neuron_mcp_env):
    status = server.get_status()
    assert status["core_status"] == "connected"
    assert "neuron" in status["supported_schemes"]


def test_neuron_mcp_server_golden_path_e2e(neuron_mcp_env):
    _, neuron_adapter, _ = neuron_mcp_env

    # 1. DISCOVER
    disc = server.discover(target_uri="neuron://staging/*")
    assert disc["status"] == "SUCCESS"
    uris = [t["uri"] for t in disc["targets"]]
    assert "neuron://staging/llama-3.1-8b" in uris
    assert "neuron://production/llama-3.1-70b" not in uris

    # 2. AUTHORIZE
    payload = {"prompt": "Summarize OASA governance invariants", "max_tokens": 64}
    auth = server.evaluate_action(
        capability_id="accelerator.neuron.infer",
        target_uri="neuron://staging/llama-3.1-8b",
        parameters=payload,
    )
    assert auth["decision"] == "ALLOW"
    assert auth["allowed"] is True
    action_id = auth["action_id"]
    token_id = auth["token_id"]

    # 3. EXECUTE
    exec_res = server.execute_action(
        action_id=action_id,
        token_id=token_id,
        target_uri="neuron://staging/llama-3.1-8b",
        payload=payload,
    )
    assert exec_res["status"] == "SUCCESS"
    assert exec_res["provider_action_id"].startswith("neuron-task-")
    assert neuron_adapter.provider_call_count == 1

    # Verify Neuron provenance chain & L3 evidence inside provider_audit
    audit = exec_res["provider_audit"]
    assert audit["provider"] == "aws-neuron"
    assert audit["provenance_chain_valid"] is True
    assert len(audit["provenance_chain"]) == 1
    assert audit["provenance_chain"][0]["operation"] == "accelerator:neuron:infer"
    l3_ev = audit["audit_event"]["l3_evidence"]
    assert l3_ev["evidence"]["integrity"] == "valid"
    assert l3_ev["evidence"]["signature"] == "valid"
    assert l3_ev["conformance"]["core-0.1"] == "PASS"
    assert l3_ev["conformance"]["accelerator-neuron-0.1"] == "PASS"

    # 4. RECORD
    action_res = server.get_action(action_id=action_id)
    assert action_res["status"] == "SUCCESS"
    prov_res = server.get_provenance(action_id=action_id)
    assert prov_res["status"] == "SUCCESS"

    # 5. VERIFY
    verify_res = server.verify_evidence(
        envelope=exec_res["envelope"],
        request_payload=payload,
        provider_audit_payload=audit,
    )
    assert verify_res["verified"] is True
    assert verify_res["status"] == "PASS"


def test_neuron_mcp_anti_theater_denial_and_replay(neuron_mcp_env):
    _, neuron_adapter, _ = neuron_mcp_env

    # Non-admin targeting production must be DENIED
    deny_auth = server.evaluate_action(
        capability_id="accelerator.neuron.infer",
        target_uri="neuron://production/llama-3.1-70b",
        parameters={"prompt": "test"},
    )
    assert deny_auth["decision"] == "DENY"
    assert deny_auth["allowed"] is False

    # Attempting execution with denied action_id must halt BEFORE NeuronBackend
    exec_denied = server.execute_action(
        action_id=deny_auth["action_id"],
        token_id="tok_fake",
        target_uri="neuron://production/llama-3.1-70b",
    )
    assert exec_denied["status"] == "FAIL"
    assert neuron_adapter.provider_call_count == 0
    assert len(neuron_adapter.backend.provenance_recorder.chain) == 0

    # Allowed action: token replay must be blocked
    allow_auth = server.evaluate_action(
        capability_id="accelerator.neuron.infer",
        target_uri="neuron://staging/llama-3.1-8b",
    )
    first = server.execute_action(
        action_id=allow_auth["action_id"],
        token_id=allow_auth["token_id"],
        target_uri="neuron://staging/llama-3.1-8b",
    )
    assert first["status"] == "SUCCESS"
    assert neuron_adapter.provider_call_count == 1

    replay = server.execute_action(
        action_id=allow_auth["action_id"],
        token_id=allow_auth["token_id"],
        target_uri="neuron://staging/llama-3.1-8b",
    )
    assert replay["status"] == "FAIL"
    assert neuron_adapter.provider_call_count == 1


def test_neuron_mcp_tampering_and_principal_isolation(neuron_mcp_env):
    auth = server.evaluate_action(
        capability_id="accelerator.neuron.infer",
        target_uri="neuron://staging/mistral-7b",
    )
    exec_res = server.execute_action(
        action_id=auth["action_id"],
        token_id=auth["token_id"],
        target_uri="neuron://staging/mistral-7b",
    )
    assert exec_res["status"] == "SUCCESS"

    # Tamper with envelope target
    tampered = copy.deepcopy(exec_res["envelope"])
    tampered["target"]["uri"] = "neuron://production/llama-3.1-70b"
    verify_tampered = server.verify_evidence(envelope=tampered)
    assert verify_tampered["verified"] is False
    assert verify_tampered["status"] == "FAIL"

    # Principal isolation: another agent cannot read action or provenance
    server.set_current_principal("agent://rogue-agent")
    assert server.get_action(action_id=auth["action_id"])["status"] == "NOT_FOUND"
    assert server.get_provenance(action_id=auth["action_id"])["status"] == "NOT_FOUND"


def test_governed_mcp_client_wrapping_neuron_infer():
    adapter = CoreEngineOASAAdapter(execution_mode="fixture")
    backend = NeuronBackend(NeuronConfig(mode="auto", enforce_policy=True, record_provenance=True))

    def neuron_infer_tool(prompt: str, model: str = "llama-3.1-8b"):
        output = backend.infer(
            lambda text: f"[neuron:{model}] {text.upper()}",
            prompt,
            context={"model": model, "source": "mcp-client"},
        )
        return {
            "provider": "aws-neuron",
            "model": model,
            "output": output,
            "provenance_head_hash": backend.provenance_recorder.latest_hash,
        }

    client = GovernedMCPClient(oasa_service=adapter, principal="agent://ml-orchestrator")
    client.register_tool(
        tool_name="neuron_infer",
        handler=neuron_infer_tool,
        capability_id="accelerator.neuron.infer",
        target_uri="neuron://staging/llama-3.1-8b",
    )

    # 1. Governed execution succeeds with full provenance & verified envelope
    res = client.call_tool("neuron_infer", arguments={"prompt": "hello neuron"})
    assert res["status"] == "SUCCESS"
    assert res["tool_calls_made"] == 1
    assert res["result"]["output"] == "[neuron:llama-3.1-8b] HELLO NEURON"
    assert backend.provenance_recorder.verify_chain_integrity() is True
    assert len(backend.provenance_recorder.chain) == 1

    gov_rec = res["governance_record"]
    verify_res = adapter.verify_evidence(
        evidence=gov_rec["envelope"],
        request_payload={"prompt": "hello neuron"},
        provider_audit_payload=gov_rec["provider_audit"],
    )
    assert verify_res["verified"] is True

    # 2. Denied production target never invokes NeuronBackend
    client.register_tool(
        tool_name="neuron_prod_infer",
        handler=neuron_infer_tool,
        capability_id="accelerator.neuron.infer",
        target_uri="neuron://production/llama-3.1-70b",
    )
    denied = client.call_tool("neuron_prod_infer", arguments={"prompt": "forbidden"})
    assert denied["status"] == "DENIED"
    assert denied["tool_calls_made"] == 0
    assert len(backend.provenance_recorder.chain) == 1  # unchanged

    # 3. Kill-switch halts further execution
    client.trigger_kill_switch()
    halted = client.call_tool("neuron_infer", arguments={"prompt": "after kill switch"})
    assert halted["status"] == "DENIED"
    assert halted["tool_calls_made"] == 0
    assert "KILL_SWITCH_ACTIVE" in halted["reason"]
