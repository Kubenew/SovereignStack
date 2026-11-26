"""
OASA Reference Adapter for Slurm (`slurm://` / `target://slurm`).
Connects SovereignStack governance to bare-metal GPU clusters via slurmrestd,
enforcing pre-action authorization and binding native Slurm job_id telemetry
into verifiable OASA Action Envelopes.
"""

from __future__ import annotations

import hashlib
import json
import time
import urllib.request
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse


@dataclass
class SlurmExecutionResult:
    provider_action_id: str
    status: str
    raw_audit: Dict[str, Any]
    audit_digest: str


class SlurmAdapter:
    """
    OASA Reference Adapter for Slurm (`slurm://` scheme).
    Implements the standard OASA Adapter Interface:
    - metadata()
    - discover(actor_id, target_uri)
    - execute(action_envelope, params=None)
    - record(action_envelope, execution_result)
    """

    SCHEME = "slurm"

    SUPPORTED_ACTIONS = [
        "infrastructure.vm.provision",
        "infrastructure.vm.status",
        "accelerator.slurm.submit_job",
        "accelerator.slurm.cancel_job",
        "accelerator.slurm.query_job",
    ]

    RESTRICTED_ACTIONS = [
        "accelerator.slurm.delete_partition",
        "infrastructure.vm.delete",
    ]

    def __init__(
        self,
        rest_url: str = "http://localhost:6820",
        jwt_token: str = "",
        user_name: str = "oasa-agent",
        execution_mode: str = "fixture",
    ):
        self.rest_url = rest_url.rstrip("/")
        self.jwt_token = jwt_token
        self.user_name = user_name
        self.execution_mode = execution_mode
        self.provider_call_count = 0
        self.executed_actions: Dict[str, Dict[str, Any]] = {}

    def _request(
        self,
        method: str,
        path: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        url = f"{self.rest_url}{path}"
        headers = {
            "X-SLURM-USER-NAME": self.user_name,
            "X-SLURM-USER-TOKEN": self.jwt_token,
            "Content-Type": "application/json",
        }
        data = json.dumps(payload).encode("utf-8") if payload else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def metadata(self) -> Dict[str, Any]:
        return {
            "adapter_id": "adapter.slurm.v0.6",
            "provider": "slurmrestd",
            "supported_schemes": [self.SCHEME],
            "supported_actions": list(self.SUPPORTED_ACTIONS),
            "restricted_actions": list(self.RESTRICTED_ACTIONS),
        }

    def discover(
        self,
        actor_id: str = "agent://default",
        target_uri: str = "slurm://*",
    ) -> List[Dict[str, Any]]:
        """Stage 1: DISCOVER available GPU partitions and node states."""
        if self.execution_mode == "live":
            partitions = self._request("GET", "/slurm/v0.0.40/partitions")
            return [
                {
                    "uri": f"slurm://live/{p.get('name', 'unknown')}",
                    "name": p.get("name", "unknown"),
                    "type": "slurm_partition",
                    "capabilities": list(self.SUPPORTED_ACTIONS),
                }
                for p in partitions.get("partitions", [])
            ]

        targets = [
            {
                "uri": "slurm://staging/h100-pod-1",
                "name": "h100-pod-1",
                "type": "slurm_partition",
                "environment": "staging",
                "gpus_per_node": 8,
                "capabilities": list(self.SUPPORTED_ACTIONS),
            },
            {
                "uri": "slurm://production/h100-pod-prod",
                "name": "h100-pod-prod",
                "type": "slurm_partition",
                "environment": "production",
                "gpus_per_node": 8,
                "capabilities": ["accelerator.slurm.query_job", "infrastructure.vm.status"],
            },
        ]

        parsed = urlparse(target_uri)
        env_filter = parsed.netloc
        if not env_filter or env_filter == "*":
            return targets
        return [t for t in targets if urlparse(t["uri"]).netloc == env_filter]

    def execute(
        self,
        action_envelope: Dict[str, Any],
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Stage 3: EXECUTE authorized intent against slurmrestd (or fixture).
        Enforces Anti-Theater invariant: unauthorized envelopes are halted before dispatch.
        """
        auth = action_envelope.get("authorization", {})
        if auth.get("decision") != "allow":
            raise PermissionError("OASA-MUST-AUTH-002: Cannot execute an unauthorized action envelope.")

        target_uri = action_envelope.get("target", {}).get("uri", "")
        cap_id = action_envelope.get("capability", {}).get("id", "")
        action_id = action_envelope["action_id"]
        partition = urlparse(target_uri).path.strip("/") or "h100-pod-1"
        job_params = params or {}

        self.provider_call_count += 1
        now_iso = datetime.now(timezone.utc).isoformat()

        if self.execution_mode == "live":
            if cap_id in ("accelerator.slurm.submit_job", "infrastructure.vm.provision"):
                job_payload = {
                    "job": {
                        "name": job_params.get("job_name", "oasa-governed-training"),
                        "partition": partition,
                        "nodes": job_params.get("nodes", 1),
                        "tres_per_node": job_params.get("gres", "gpu:8"),
                        "script": job_params.get("script", "#!/bin/bash\necho oasa-governed\n"),
                        "current_working_directory": job_params.get("cwd", "/tmp"),
                    }
                }
                response = self._request("POST", "/slurm/v0.0.40/job/submit", job_payload)
                job_id = str(response["job_id"])
            else:
                response = {"status": "OK", "partition": partition, "capability": cap_id}
                job_id = f"slurm-op-{uuid.uuid4().hex[:8]}"
        else:
            job_id = f"slurm-job-{uuid.uuid4().hex[:8]}"
            response = {
                "job_id": job_id,
                "partition": partition,
                "nodes": job_params.get("nodes", 1),
                "gres": job_params.get("gres", "gpu:8"),
                "mode": "fixture",
            }

        raw_audit = {
            "timestamp": int(time.time()),
            "provider": "slurmrestd",
            "provider_action_id": job_id,
            "partition": partition,
            "target_uri": target_uri,
            "response": response,
        }
        canonical = json.dumps(raw_audit, sort_keys=True, separators=(",", ":")).encode("utf-8")
        digest = hashlib.sha256(canonical).hexdigest()

        slurm_res = SlurmExecutionResult(
            provider_action_id=job_id,
            status="SUBMITTED" if cap_id in ("accelerator.slurm.submit_job", "infrastructure.vm.provision") else "SUCCESS",
            raw_audit=raw_audit,
            audit_digest=digest,
        )

        execution_record = {
            "status": "SUCCESS",
            "provider": "slurmrestd",
            "provider_action_id": slurm_res.provider_action_id,
            "slurm_status": slurm_res.status,
            "audit_digest": slurm_res.audit_digest,
            "target_uri": target_uri,
            "capability_id": cap_id,
            "executed_at": now_iso,
            "details": slurm_res.raw_audit,
        }
        self.executed_actions[action_id] = execution_record
        return execution_record

    def record(self, action_envelope: Dict[str, Any], execution_result: Dict[str, Any]) -> Dict[str, Any]:
        """Stage 4: RECORD native Slurm audit evidence bound to the OASA action."""
        return {
            "provider": "slurmrestd",
            "provider_action_id": execution_result["provider_action_id"],
            "oasa_action_id": action_envelope["action_id"],
            "timestamp": execution_result["executed_at"],
            "audit_digest": execution_result.get("audit_digest"),
            "audit_event": {
                "event_type": "SLURM_WORKLOAD_SUBMISSION",
                "actor": action_envelope.get("actor", {}).get("id"),
                "target": execution_result["target_uri"],
                "capability": execution_result["capability_id"],
                "details": execution_result.get("details", {}),
            },
        }
