"""
OASA Reference Adapter for AWS Neuron Accelerators.
Bridges SovereignStack CoreEngine / MCP Gateway with NeuronBackend,
enforcing pre-execution authorization, model routing, Ed25519 provenance
chains, and OASA L3 cryptographic evidence generation.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlparse
import uuid

from .backend import NeuronBackend


class NeuronAdapter:
    """
    OASA Execution Adapter for AWS Neuron (`neuron://` scheme).
    Implements the standard OASA Adapter Interface:
    - metadata()
    - discover(actor_id, target_uri)
    - execute(action_envelope)
    - record(action_envelope, execution_result)
    """

    SCHEME = "neuron"

    SUPPORTED_ACTIONS = [
        "accelerator.neuron.infer",
        "accelerator.neuron.trace",
        "accelerator.neuron.load",
        "accelerator.neuron.health",
        "accelerator.neuron.route",
    ]

    RESTRICTED_ACTIONS = [
        "accelerator.neuron.delete",
        "accelerator.neuron.bypass_governance",
    ]

    def __init__(
        self,
        backend: Optional[NeuronBackend] = None,
        model_registry: Optional[Dict[str, Callable[..., Any]]] = None,
        execution_mode: str = "fixture",
    ):
        self.backend = backend or NeuronBackend()
        self.model_registry: Dict[str, Callable[..., Any]] = model_registry or {}
        self.execution_mode = execution_mode
        self.provider_call_count = 0
        self.executed_actions: Dict[str, Dict[str, Any]] = {}

    def register_model(self, model_name: str, model_callable: Callable[..., Any]) -> None:
        """Register a model or compiled Neuron wrapper for governed inference."""
        self.model_registry[model_name] = model_callable

    def metadata(self) -> Dict[str, Any]:
        return {
            "adapter_id": "adapter.aws_neuron.v0.6",
            "provider": "aws-neuron",
            "supported_schemes": [self.SCHEME],
            "supported_actions": list(self.SUPPORTED_ACTIONS),
            "restricted_actions": list(self.RESTRICTED_ACTIONS),
        }

    def discover(self, actor_id: str, target_uri: str) -> List[Dict[str, Any]]:
        """Discover available AWS Neuron accelerator targets matching target_uri."""
        health = self.backend.health()
        targets = [
            {
                "uri": "neuron://staging/llama-3.1-8b",
                "name": "llama-3.1-8b",
                "type": "neuron_model",
                "environment": "staging",
                "hardware": health,
                "capabilities": ["accelerator.neuron.infer", "accelerator.neuron.route", "accelerator.neuron.health"],
            },
            {
                "uri": "neuron://staging/mistral-7b",
                "name": "mistral-7b",
                "type": "neuron_model",
                "environment": "staging",
                "hardware": health,
                "capabilities": ["accelerator.neuron.infer", "accelerator.neuron.route", "accelerator.neuron.health"],
            },
            {
                "uri": "neuron://production/llama-3.1-70b",
                "name": "llama-3.1-70b",
                "type": "neuron_model",
                "environment": "production",
                "hardware": health,
                "capabilities": ["accelerator.neuron.health", "accelerator.neuron.route"],
            },
        ]

        parsed = urlparse(target_uri)
        env_filter = parsed.netloc
        path_filter = parsed.path.strip("/")
        if not env_filter or env_filter == "*":
            return targets

        filtered = [t for t in targets if urlparse(t["uri"]).netloc == env_filter]
        if path_filter and path_filter != "*":
            filtered = [t for t in filtered if urlparse(t["uri"]).path.strip("/") == path_filter]
        return filtered

    def _resolve_model_name(self, target_uri: str) -> str:
        parsed = urlparse(target_uri)
        path = parsed.path.strip("/")
        return path or "llama-3.1-8b"

    def execute(self, action_envelope: Dict[str, Any]) -> Dict[str, Any]:
        """
        Execute an authorized Neuron accelerator action.
        Enforces Anti-Theater invariant: unauthorized envelopes are rejected before touching backend.
        """
        auth = action_envelope.get("authorization", {})
        if auth.get("decision") != "allow":
            raise PermissionError("OASA-MUST-AUTH-002: Cannot execute an unauthorized action envelope.")

        target_uri = action_envelope.get("target", {}).get("uri", "")
        cap_id = action_envelope.get("capability", {}).get("id", "")
        actor_id = action_envelope.get("actor", {}).get("id", "agent://unknown")
        action_id = action_envelope["action_id"]
        model_name = self._resolve_model_name(target_uri)

        health = self.backend.health()
        route_decision = self.backend.model_router.route_workload(
            model_name=model_name,
            hardware_info=health,
        )
        if not route_decision.allowed and cap_id == "accelerator.neuron.infer":
            raise RuntimeError(f"Neuron routing denied for '{model_name}': {route_decision.reason}")

        self.provider_call_count += 1
        provider_action_id = f"neuron-task-{uuid.uuid4().hex[:8]}"
        now_iso = datetime.now(timezone.utc).isoformat()

        details: Dict[str, Any] = {
            "model_name": model_name,
            "route": asdict(route_decision),
            "execution_mode": self.execution_mode,
        }

        if cap_id == "accelerator.neuron.infer":
            model_fn = self.model_registry.get(model_name)
            if model_fn is None:
                if self.execution_mode == "live":
                    raise RuntimeError(f"Model '{model_name}' not registered for live Neuron execution")
                def _fixture_model(*args: Any, **kwargs: Any) -> str:
                    return f"[neuron:{model_name}] governed_inference_ok"

                model_fn = _fixture_model

            output = self.backend.infer(
                model_fn,
                request_id=action_id,
                context={
                    "actor_id": actor_id,
                    "target_uri": target_uri,
                    "capability_id": cap_id,
                },
            )
            l3_evidence = self.backend.generate_evidence(
                workload_uri=target_uri,
                operation="accelerator:neuron:infer",
                authorization_decision={
                    "decision": "allow",
                    "action_id": action_id,
                    "actor_id": actor_id,
                    "policy_ref": action_envelope.get("policy", {}).get("id", "policy-production-safety-v1"),
                },
            )
            details["output"] = output
            details["l3_evidence"] = l3_evidence
            details["provenance_head_hash"] = self.backend.provenance_recorder.latest_hash
            details["provenance_chain_length"] = len(self.backend.provenance_recorder.chain)
        elif cap_id == "accelerator.neuron.health":
            details["health"] = health
        elif cap_id == "accelerator.neuron.route":
            details["route_decision"] = asdict(route_decision)

        execution_record = {
            "status": "SUCCESS",
            "provider": "aws-neuron",
            "provider_action_id": provider_action_id,
            "target_uri": target_uri,
            "capability_id": cap_id,
            "executed_at": now_iso,
            "details": details,
        }
        self.executed_actions[action_id] = execution_record
        return execution_record

    def record(self, action_envelope: Dict[str, Any], execution_result: Dict[str, Any]) -> Dict[str, Any]:
        """Produce provider audit evidence bound to the Neuron Ed25519 provenance chain."""
        chain_valid = self.backend.provenance_recorder.verify_chain_integrity()
        return {
            "provider": "aws-neuron",
            "provider_action_id": execution_result["provider_action_id"],
            "oasa_action_id": action_envelope["action_id"],
            "timestamp": execution_result["executed_at"],
            "provenance_chain_valid": chain_valid,
            "provenance_head_hash": self.backend.provenance_recorder.latest_hash,
            "provenance_signer_public_key": self.backend.provenance_recorder.public_key_hex,
            "provenance_chain": list(self.backend.provenance_recorder.chain),
            "audit_event": {
                "event_type": "ACCELERATOR_WORKLOAD_EXECUTION",
                "actor": action_envelope.get("actor", {}).get("id"),
                "target": execution_result["target_uri"],
                "capability": execution_result["capability_id"],
                "result_status": execution_result["status"],
                "l3_evidence": execution_result.get("details", {}).get("l3_evidence"),
            },
        }
