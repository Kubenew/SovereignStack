"""
Runtime Shield & Exfiltration Prevention Tests — OASA Conformance L1/L2
"""

import sys
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "ss-runtime"))
sys.path.insert(0, str(ROOT / "integrations" / "microvm" / "adapter"))


def test_network_policy_exists():
    """Verify that a NetworkPolicy manifest exists for air-gap enforcement."""
    k8s_dir = ROOT / "k8s"
    policy_files = [
        k8s_dir / "sovereign-network-policy.yaml",
        k8s_dir / "network-policy.yaml",
    ]
    found = any(f.exists() for f in policy_files)
    assert found, f"No network policy found in {k8s_dir}"


def test_helm_network_policy_exists():
    """Verify the Helm chart includes a NetworkPolicy template."""
    helm_dir = ROOT / "charts/sovereignstack/templates"
    policy_file = helm_dir / "network-policy.yaml"
    assert policy_file.exists(), f"Helm NetworkPolicy template not found at {policy_file}"


@patch("socket.create_connection")
def test_network_isolation_detection(mock_connect):
    """Runtime shield must detect when network isolation is breached."""
    from tools.runtime_shield import RuntimeShield

    mock_connect.side_effect = OSError("Connection blocked")
    shield = RuntimeShield.__new__(RuntimeShield)
    shield.air_gapped = True
    shield.mem_threshold_mb = 512
    shield.compliance_lock = True

    result = shield.verify_network_isolation()
    assert result is True, f"Expected True (isolated), got {result}"


@patch("socket.create_connection")
def test_network_isolation_breach(mock_connect):
    """Runtime shield must identify when network isolation is breached."""
    from tools.runtime_shield import RuntimeShield

    mock_connect.return_value = MagicMock()
    shield = RuntimeShield.__new__(RuntimeShield)
    shield.air_gapped = True
    shield.mem_threshold_mb = 512
    shield.compliance_lock = True

    result = shield.verify_network_isolation()
    assert result is False, f"Expected False (breach detected), got {result}"


@pytest.mark.level("L2")
def test_exfiltration_blocked_domains():
    """Verify the blocked AI API domains list is comprehensive."""
    from tools.sovereign_stack import BLOCKED_DOMAINS

    required_domains = [
        "api.openai.com",
        "api.anthropic.com",
        "api.cohere.ai",
        "api.mistral.ai",
        "api.deepseek.com",
    ]
    for domain in required_domains:
        assert domain in BLOCKED_DOMAINS, f"Missing required blocked domain: {domain}"
    assert len(BLOCKED_DOMAINS) >= 10, "Blocked domains list should have 10+ entries"


# --- Extended L2 Tests: Ring-0 eBPF Warden & AMD SVM MicroVM Isolation ---

@pytest.mark.level("L2")
def test_l2_ebpf_warden_blocks_unauthorized_egress():
    """Ring-0 eBPF warden must block unauthorized network egress with zero provider execution."""
    from ebpf_warden_bridge import EbpfWardenShield

    shield = EbpfWardenShield(warden_bin=Path("05-ebpf-jev/src/warden"))
    assert shield.run_conformance_probe() is True


@pytest.mark.level("L2")
def test_l2_ebpf_warden_generates_deterministic_denial_digest():
    """Every eBPF blocked fork/egress event must generate a canonical SHA-256 evidence digest."""
    from ebpf_warden_bridge import EbpfWardenShield

    shield = EbpfWardenShield(warden_bin=Path("05-ebpf-jev/src/warden"))
    event = {
        "pid": 1337,
        "comm": "rogue-subagent",
        "syscall": "fork()->connect()",
        "dst_ip": "203.0.113.10:8080",
        "blocked": True,
    }
    record = shield.evaluate_event(event)
    assert record["verdict"] == "DENY"
    assert record["provider_actions_executed"] == 0
    assert len(record["evidence_sha256"]) == 64


@pytest.mark.level("L2")
def test_l2_microvm_fail_closed_without_auth_token():
    """target://microvm must refuse execution if the single-use authorization token is missing."""
    from microvm_adapter import MicroVmAdapter

    adapter = MicroVmAdapter()
    with pytest.raises(PermissionError, match="Fail-Closed"):
        adapter.execute(
            auth_token="",
            action="EXEC_ISOLATED_AGENT",
            target="target://microvm/enclave-01",
            params={"memory_mb": 4096},
        )


@pytest.mark.level("L2")
def test_l2_microvm_executes_with_npt_isolation():
    """Authorized microVM execution runs inside an AMD SVM NPT enclave with WAN egress disabled."""
    from microvm_adapter import MicroVmAdapter

    adapter = MicroVmAdapter()
    discovery = adapter.discover()
    assert "Nested-Page-Tables" in discovery["hardware_isolation"]

    result = adapter.execute(
        auth_token="oasa-tok-single-use-9981",
        action="EXEC_ISOLATED_AGENT",
        target="target://microvm/enclave-01",
        params={"memory_mb": 4096},
    )
    assert result.status == "EXECUTED_ISOLATED"
    assert result.npt_isolated is True
    assert result.raw_audit["wan_egress"] == "disabled"
    assert len(result.audit_digest) == 64

