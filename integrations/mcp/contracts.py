"""
OASA Integration Contracts for Model Context Protocol (MCP)
Specification: SovereignStack MCP Gateway & Interoperability Layer
"""

from __future__ import annotations

import logging
import os
import time
import uuid
from typing import Any, Dict, List, Optional, Protocol

logger = logging.getLogger(__name__)


class OASAService(Protocol):
    """
    Adapter boundary between Model Context Protocol (MCP) and SovereignStack OASA Core.
    Guarantees that MCP transports requests while SovereignStack strictly controls:
    - DISCOVER: Capability & target scoping
    - AUTHORIZE: SIRA policy evaluation & single-use atomic lease issuance
    - EXECUTE: Controlled boundary with atomic token consumption before provider call
    - RECORD: Cryptographic action envelopes & provenance
    - VERIFY: Stateless independent evidence verification
    """

    def get_status(self) -> Dict[str, Any]:
        """Return gateway and governance health status."""
        ...

    def discover(self, principal: str, target_uri: str = "morpheus://vm/*") -> Dict[str, Any]:
        """Return capabilities and target resources authorized for the caller."""
        ...

    def evaluate_action(
        self,
        principal: str,
        capability_id: str,
        target_uri: str,
        parameters: Optional[Dict[str, Any]] = None,
        delegation: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """
        Evaluate an action against OASA policies without executing it.
        Returns authorization decision (allow/deny), action_id, single-use token (if allowed),
        and cryptographic action envelope.
        """
        ...

    def begin_execution(
        self,
        principal: str,
        action_id: str,
        token_id: str,
        target_uri: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Atomically validate authorization, consume the single-use token,
        and issue an execution permit BEFORE any provider or tool handler executes.
        Anti-theater guarantee: Denied, replayed, or expired tokens are halted here.
        """
        ...

    def complete_execution(
        self,
        permit: Dict[str, Any],
        result: Any,
        execution_status: str = "SUCCESS",
    ) -> Dict[str, Any]:
        """
        Record provider execution results and generate cryptographically bound
        Action Envelope / Provenance evidence.
        """
        ...

    def execute_action(
        self,
        principal: str,
        action_id: str,
        token_id: str,
        target_uri: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Execute an authorized action by presenting the single-use token to the execution plane.
        Guarantees that denied or unauthenticated actions never reach execution backends.
        """
        ...

    def get_action(self, principal: str, action_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve an action envelope by action_id with principal ownership verification."""
        ...

    def get_provenance(self, principal: str, action_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve the immutable provenance and audit record for an action with ownership check."""
        ...

    def verify_evidence(
        self,
        evidence: Dict[str, Any],
        request_payload: Optional[Dict[str, Any]] = None,
        provider_audit_payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Invoke the independent cryptographic verifier on an OASA Action Envelope
        or evidence package.
        """
        ...

    def request_human_approval(
        self,
        principal: str,
        action_id: str,
        justification: str,
    ) -> Dict[str, Any]:
        """Submit a sensitive action to the human override / approval workflow."""
        ...


class UnconfiguredOASAService:
    """
    Safe bootstrap implementation of OASAService.
    Fail-closed: Never authorizes execution, returns empty discovery,
    and rejects verification claims.
    """

    def get_status(self) -> Dict[str, Any]:
        return {
            "service": "SovereignStack MCP",
            "adapter_status": "running",
            "core_status": "not_configured",
            "governance_mode": "FAIL_CLOSED",
        }

    def discover(self, principal: str, target_uri: str = "morpheus://vm/*") -> Dict[str, Any]:
        return {
            "principal": principal,
            "capabilities": [],
            "targets": [],
            "status": "core_not_configured",
        }

    def evaluate_action(
        self,
        principal: str,
        capability_id: str,
        target_uri: str,
        parameters: Optional[Dict[str, Any]] = None,
        delegation: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        return {
            "decision": "NOT_EVALUATED",
            "authorized": False,
            "allowed": False,
            "reason": "Policy engine integration is not configured.",
            "principal": principal,
            "capability_id": capability_id,
            "target_uri": target_uri,
        }

    def begin_execution(
        self,
        principal: str,
        action_id: str,
        token_id: str,
        target_uri: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return {
            "allowed": False,
            "status": "FAIL",
            "error": "CORE_NOT_CONFIGURED: Execution disabled until OASA core is connected.",
        }

    def complete_execution(
        self,
        permit: Dict[str, Any],
        result: Any,
        execution_status: str = "SUCCESS",
    ) -> Dict[str, Any]:
        return {
            "status": "FAIL",
            "error": "CORE_NOT_CONFIGURED: Recording disabled until OASA core is connected.",
        }

    def execute_action(
        self,
        principal: str,
        action_id: str,
        token_id: str,
        target_uri: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return {
            "status": "FAIL",
            "error": "CORE_NOT_CONFIGURED: Execution disabled until OASA core is connected.",
        }

    def get_action(self, principal: str, action_id: str) -> Optional[Dict[str, Any]]:
        return None

    def get_provenance(self, principal: str, action_id: str) -> Optional[Dict[str, Any]]:
        return None

    def verify_evidence(
        self,
        evidence: Dict[str, Any],
        request_payload: Optional[Dict[str, Any]] = None,
        provider_audit_payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return {
            "verified": False,
            "status": "FAIL",
            "reason": "Cryptographic verifier is not configured.",
        }

    def request_human_approval(
        self,
        principal: str,
        action_id: str,
        justification: str,
    ) -> Dict[str, Any]:
        return {
            "status": "DENIED",
            "reason": "Human approval workflow backend is not configured.",
            "action_id": action_id,
        }


class CoreEngineOASAAdapter:
    """
    Production adapter bridging the MCP Gateway directly into SovereignStack's
    CoreEngine and registered execution adapters (Morpheus, K8s, etc.).
    """

    AUDITOR_ROLES = {"human://security-officer", "agent://auditor", "human://admin"}

    def __init__(self, core_engine: Any = None, execution_mode: Optional[str] = None):
        mode = execution_mode or os.getenv("OASA_MCP_BACKEND_MODE", os.getenv("OASA_MCP_BACKEND", "fixture")).lower()

        if core_engine is None:
            from conformance.core_engine import CoreEngine
            from integrations.morpheus.adapter.morpheus_adapter import MorpheusAdapter
            from integrations.accelerators.aws_neuron.oasa_adapter import NeuronAdapter

            self.engine = CoreEngine()

            # If production/live mode is explicitly requested, verify credentials
            if mode in ("production", "live"):
                live_endpoint = os.getenv("MORPHEUS_URL") or os.getenv("MORPHEUS_ENDPOINT")
                live_key = os.getenv("MORPHEUS_API_KEY") or os.getenv("MORPHEUS_TOKEN")
                if not live_endpoint or not live_key:
                    raise RuntimeError(
                        "OASA-MCP-ERR-001: Backend mode 'production/live' requested, but MORPHEUS_URL "
                        "and MORPHEUS_API_KEY are not configured. Refusing to start in unverified live mode."
                    )
                morpheus = MorpheusAdapter(endpoint=live_endpoint)
            else:
                morpheus = MorpheusAdapter(execution_mode="fixture")

            self.engine.register_adapter(morpheus.SCHEME, morpheus)
            neuron_adapter = NeuronAdapter(execution_mode="fixture" if mode not in ("production", "live") else "live")
            self.engine.register_adapter(neuron_adapter.SCHEME, neuron_adapter)
        else:
            self.engine = core_engine

        self.execution_mode = mode
        self.human_approvals: Dict[str, Dict[str, Any]] = {}

    def get_status(self) -> Dict[str, Any]:
        return {
            "service": "SovereignStack MCP Gateway",
            "adapter_status": "running",
            "core_status": "connected",
            "execution_mode": self.execution_mode,
            "governance_mode": "STRICT_ENFORCEMENT",
            "supported_schemes": list(self.engine.adapters.keys()),
            "registered_actions_count": len(self.engine.action_registry),
        }

    def discover(self, principal: str, target_uri: str = "morpheus://vm/*") -> Dict[str, Any]:
        result = self.engine.discover(actor_id=principal, target_uri=target_uri)
        return {
            "principal": principal,
            "target_uri": target_uri,
            "status": result.get("status", "FAIL"),
            "targets": result.get("targets", []),
            "supported_schemes": result.get("supported_schemes", []),
        }

    def evaluate_action(
        self,
        principal: str,
        capability_id: str,
        target_uri: str,
        parameters: Optional[Dict[str, Any]] = None,
        delegation: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        auth_result = self.engine.authorize(
            actor_id=principal,
            actor_type="agent",
            capability_id=capability_id,
            target_uri=target_uri,
            delegation=delegation or [],
            parameters=parameters or {},
        )
        decision = auth_result.get("decision", "deny")
        return {
            "decision": decision.upper(),
            "allowed": (decision == "allow"),
            "authorized": (decision == "allow"),
            "action_id": auth_result.get("action_id"),
            "token_id": auth_result.get("token_id"),
            "expires_at": auth_result.get("expires_at"),
            "reason": auth_result.get("reason"),
            "envelope": auth_result.get("envelope"),
        }

    def begin_execution(
        self,
        principal: str,
        action_id: str,
        token_id: str,
        target_uri: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Phase 1 of Governed Execution: Atomically consume token and authorize dispatch.
        Guarantees Anti-Theater invariant: Denied/replayed tokens halt BEFORE provider calls.
        """
        if action_id not in self.engine.action_registry:
            return {"allowed": False, "status": "FAIL", "error": "ACTION_NOT_FOUND"}

        envelope = self.engine.action_registry[action_id]
        if envelope.get("authorization", {}).get("decision") != "allow":
            return {"allowed": False, "status": "FAIL", "error": "CANNOT_EXECUTE_DENIED_ACTION"}

        # Principal ownership check
        actor_id = envelope.get("actor", {}).get("id")
        if actor_id != principal and principal not in self.AUDITOR_ROLES:
            return {"allowed": False, "status": "FAIL", "error": "PRINCIPAL_MISMATCH"}

        # Atomic token check & consume
        success, reason = self.engine.token_store.consume_token(
            token_id=token_id,
            presenting_actor_id=principal,
            target_uri=target_uri,
        )
        if not success:
            return {"allowed": False, "status": "FAIL", "error": reason}

        permit_id = f"prm_{uuid.uuid4().hex[:16]}"
        return {
            "allowed": True,
            "status": "PERMITTED",
            "permit_id": permit_id,
            "action_id": action_id,
            "token_id": token_id,
            "principal": principal,
            "target_uri": target_uri,
            "envelope": envelope,
            "payload": payload or {},
        }

    def complete_execution(
        self,
        permit: Dict[str, Any],
        result: Any,
        execution_status: str = "SUCCESS",
    ) -> Dict[str, Any]:
        """
        Phase 2 of Governed Execution: Ingest provider execution result and update envelope.
        """
        if not permit.get("allowed"):
            return {"status": "FAIL", "error": "CANNOT_COMPLETE_UNPERMITTED_EXECUTION"}

        from conformance.action_envelope import ActionEnvelopeBuilder

        envelope = permit["envelope"]
        action_id = permit["action_id"]
        token_id = permit["token_id"]

        exec_details = result if isinstance(result, dict) else {"output": str(result)}
        provider_name = exec_details.get("provider", "mcp-tool")
        provider_action_id = exec_details.get("provider_action_id", f"pact-{uuid.uuid4().hex[:12]}")

        provider_audit_payload = {
            "provider": provider_name,
            "status": execution_status,
            "provider_action_id": provider_action_id,
            "timestamp": int(time.time()),
            "details": exec_details,
        }

        # Update envelope with execution & provenance details
        updated_envelope = ActionEnvelopeBuilder.create_envelope(
            action_id=envelope["action_id"],
            actor_id=envelope["actor"]["id"],
            actor_type=envelope["actor"]["type"],
            capability_id=envelope["capability"]["id"],
            target_uri=envelope["target"]["uri"],
            decision="allow",
            token_id=token_id,
            delegation=envelope.get("delegation"),
            policy_id=envelope.get("policy", {}).get("id"),
            provider=provider_name,
            provider_action_id=provider_action_id,
            request_payload=permit.get("payload", {}),
            provider_audit_payload=provider_audit_payload,
            signer=self.engine.signer,
        )

        self.engine.action_registry[action_id] = updated_envelope
        return {
            "status": execution_status,
            "action_id": action_id,
            "provider_action_id": provider_action_id,
            "envelope": updated_envelope,
            "provider_audit": provider_audit_payload,
        }

    def execute_action(
        self,
        principal: str,
        action_id: str,
        token_id: str,
        target_uri: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return self.engine.execute(
            action_id=action_id,
            token_id=token_id,
            presenting_actor_id=principal,
            target_uri=target_uri,
            payload=payload or {},
        )

    def get_action(self, principal: str, action_id: str) -> Optional[Dict[str, Any]]:
        envelope = self.engine.record(action_id)
        if not envelope:
            return None

        # Enforce principal ownership check: caller must be actor or authorized auditor
        actor_id = envelope.get("actor", {}).get("id")
        if actor_id != principal and principal not in self.AUDITOR_ROLES:
            logger.warning(
                "Access denied to action '%s': requested by '%s' but owned by '%s'",
                action_id,
                principal,
                actor_id,
            )
            return None

        return envelope

    def get_provenance(self, principal: str, action_id: str) -> Optional[Dict[str, Any]]:
        envelope = self.get_action(principal=principal, action_id=action_id)
        if not envelope:
            return None
        return {
            "action_id": action_id,
            "provenance": envelope.get("evidence", {}),
            "authorization": envelope.get("authorization", {}),
            "execution": envelope.get("execution", {}),
        }

    def verify_evidence(
        self,
        evidence: Dict[str, Any],
        request_payload: Optional[Dict[str, Any]] = None,
        provider_audit_payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        envelope = evidence.get("envelope", evidence)
        valid, checks = self.engine.verify(
            envelope=envelope,
            request_payload=request_payload,
            provider_audit_payload=provider_audit_payload,
        )
        return {
            "verified": valid,
            "status": "PASS" if valid else "FAIL",
            "checks": checks,
        }

    def request_human_approval(
        self,
        principal: str,
        action_id: str,
        justification: str,
    ) -> Dict[str, Any]:
        request_id = f"appr_{uuid.uuid4().hex[:12]}"
        now = int(time.time())
        record = {
            "request_id": request_id,
            "principal": principal,
            "action_id": action_id,
            "justification": justification,
            "status": "PENDING_REVIEW",
            "required_role": "human://supervisor",
            "created_at": now,
            "decided_at": None,
            "approver": None,
        }
        self.human_approvals[action_id] = record
        return {
            "status": "PENDING_REVIEW",
            "request_id": request_id,
            "action_id": action_id,
            "message": f"Action {action_id} submitted to human supervisor for review.",
        }

    def approve_human_action(
        self,
        approver_principal: str,
        action_id: str,
        decision: str = "ALLOW",
    ) -> Dict[str, Any]:
        """Approve or deny a pending human approval request with role verification."""
        if not approver_principal.startswith("human://"):
            return {
                "status": "FAIL",
                "error": f"Invalid approver '{approver_principal}': must be an authenticated human identity.",
            }

        if action_id not in self.human_approvals:
            return {"status": "FAIL", "error": f"Approval request for action '{action_id}' not found."}

        record = self.human_approvals[action_id]
        record["status"] = "APPROVED" if decision.upper() == "ALLOW" else "REJECTED"
        record["approver"] = approver_principal
        record["decided_at"] = int(time.time())

        return {
            "status": record["status"],
            "action_id": action_id,
            "approver": approver_principal,
            "record": record,
        }
