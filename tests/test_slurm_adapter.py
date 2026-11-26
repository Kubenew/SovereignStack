"""
Unit & CoreEngine Integration Tests for the OASA Slurm Adapter (`slurm://`).
"""

import json
from unittest.mock import MagicMock, patch

import pytest

from conformance.core_engine import CoreEngine
from integrations.slurm.adapter.slurm_adapter import SlurmAdapter


def test_slurm_adapter_golden_path_fixture():
    engine = CoreEngine()
    slurm = SlurmAdapter(execution_mode="fixture")
    engine.register_adapter(slurm.SCHEME, slurm)

    # 1. DISCOVER
    disc = engine.discover(actor_id="agent://ml-trainer", target_uri="slurm://staging/*")
    assert disc["status"] == "SUCCESS"
    assert len(disc["targets"]) == 1
    assert disc["targets"][0]["uri"] == "slurm://staging/h100-pod-1"

    # 2. AUTHORIZE
    auth = engine.authorize(
        actor_id="agent://ml-trainer",
        actor_type="agent",
        capability_id="accelerator.slurm.submit_job",
        target_uri="slurm://staging/h100-pod-1",
    )
    assert auth["decision"] == "allow"

    # 3. EXECUTE + 4. RECORD
    exec_res = engine.execute(
        action_id=auth["action_id"],
        token_id=auth["token_id"],
        presenting_actor_id="agent://ml-trainer",
        target_uri="slurm://staging/h100-pod-1",
    )
    assert exec_res["status"] == "SUCCESS"
    assert exec_res["provider_action_id"].startswith("slurm-job-")
    assert slurm.provider_call_count == 1
    assert exec_res["provider_audit"]["provider"] == "slurmrestd"

    # 5. VERIFY
    valid, _ = engine.verify(
        envelope=exec_res["envelope"],
        request_payload={},
        provider_audit_payload=exec_res["provider_audit"],
    )
    assert valid is True


def test_slurm_adapter_anti_theater_denial():
    engine = CoreEngine()
    slurm = SlurmAdapter(execution_mode="fixture")
    engine.register_adapter(slurm.SCHEME, slurm)

    auth = engine.authorize(
        actor_id="agent://ml-trainer",
        actor_type="agent",
        capability_id="accelerator.slurm.submit_job",
        target_uri="slurm://production/h100-pod-prod",
    )
    assert auth["decision"] == "deny"

    with pytest.raises(PermissionError, match="OASA-MUST-AUTH-002"):
        slurm.execute(auth["envelope"])
    assert slurm.provider_call_count == 0


def test_slurm_adapter_live_slurmrestd_mock():
    slurm = SlurmAdapter(rest_url="http://slurm.internal:6820", jwt_token="jwt-123", execution_mode="live")

    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps({"job_id": 98765}).encode("utf-8")
    mock_resp.__enter__.return_value = mock_resp

    with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
        envelope = {
            "action_id": "act_test_slurm",
            "actor": {"id": "agent://ml-trainer"},
            "authorization": {"decision": "allow"},
            "capability": {"id": "accelerator.slurm.submit_job"},
            "target": {"uri": "slurm://eu-west/h100-pod-1"},
        }
        res = slurm.execute(envelope, params={"nodes": 2, "gres": "gpu:8", "script": "#!/bin/bash\npython train.py"})
        assert res["provider_action_id"] == "98765"
        assert res["slurm_status"] == "SUBMITTED"
        assert len(res["audit_digest"]) == 64
        mock_urlopen.assert_called_once()
