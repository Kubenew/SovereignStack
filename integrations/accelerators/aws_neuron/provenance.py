"""
OASA Provenance and Verification Adapters for AWS Neuron Accelerator.
Produces tamper-evident cryptographic chains with Ed25519 signatures
and OASA L3 evidence packages.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from typing import Dict, Any, List, Optional, Tuple

from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.exceptions import InvalidSignature


def canonical_json(data: Any) -> str:
    """Serialize dictionary to deterministic, canonical JSON (RFC 8785 style)."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha256_text(text: str) -> str:
    """Compute SHA-256 hex digest of a string."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def compute_object_digest(obj: Any) -> str:
    """
    Compute a deterministic SHA-256 digest of a model, tensor collection,
    or bytes artifact. Avoids non-reproducible memory address fallbacks.
    """
    if obj is None:
        return "0" * 64
    if isinstance(obj, (bytes, bytearray)):
        return hashlib.sha256(obj).hexdigest()
    if isinstance(obj, str):
        return hashlib.sha256(obj.encode("utf-8")).hexdigest()

    # For PyTorch models with state_dict
    if hasattr(obj, "state_dict"):
        try:
            sd = obj.state_dict()
            hasher = hashlib.sha256()
            for key in sorted(sd.keys()):
                hasher.update(key.encode("utf-8"))
                val = sd[key]
                if hasattr(val, "cpu"):
                    val = val.cpu()
                if hasattr(val, "numpy"):
                    hasher.update(val.numpy().tobytes())
                elif hasattr(val, "tobytes"):
                    hasher.update(val.tobytes())
            return hasher.hexdigest()
        except Exception:
            pass

    # For TorchScript / JIT compiled models with bytecode/graph
    if hasattr(obj, "graph") or hasattr(obj, "code"):
        try:
            code_str = str(getattr(obj, "code", getattr(obj, "graph", "")))
            return hashlib.sha256(code_str.encode("utf-8")).hexdigest()
        except Exception:
            pass

    # For dummy or synthetic model objects in tests: inspect class and static attributes
    if hasattr(obj, "__class__"):
        attrs = []
        for k in sorted(dir(obj)):
            if not k.startswith("_"):
                v = getattr(obj, k)
                if isinstance(v, (int, float, str, bool)):
                    attrs.append(f"{k}={v}")
        if attrs:
            desc = f"{obj.__class__.__module__}.{obj.__class__.__name__}:" + ";".join(attrs)
            return hashlib.sha256(desc.encode("utf-8")).hexdigest()

    # If the artifact cannot be measured reproducibly, do NOT use id(obj).
    # Return an explicit unsupported-digest marker for downstream verification.
    return "sha256:unsupported-non-reproducible-object"


class NeuronProvenanceRecorder:
    """
    Maintains a cryptographically signed append-only event chain
    tracking model lifecycle actions on AWS Neuron hardware using Ed25519.
    """

    GENESIS_HASH = "0000000000000000000000000000000000000000000000000000000000000000"

    def __init__(self, private_key: Optional[ed25519.Ed25519PrivateKey] = None):
        self._private_key = private_key or ed25519.Ed25519PrivateKey.generate()
        self._public_key = self._private_key.public_key()
        self.chain: List[Dict[str, Any]] = []

    @property
    def public_key_hex(self) -> str:
        return self._public_key.public_bytes_raw().hex()

    @property
    def latest_hash(self) -> str:
        if not self.chain:
            return self.GENESIS_HASH
        return self.chain[-1]["content_hash"]

    def record_event(
        self,
        event_type: str,
        operation: str,
        actor_id: str,
        facts: Dict[str, Any],
        request_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Append a signed, tamper-evident event to the provenance log.
        """
        prev_hash = self.latest_hash
        req_id = request_id or f"req-{uuid.uuid4().hex[:12]}"
        timestamp = int(time.time())

        event_body = {
            "event_id": f"evt-{uuid.uuid4().hex[:12]}",
            "event_type": event_type,
            "operation": operation,
            "actor_id": actor_id,
            "request_id": req_id,
            "timestamp": timestamp,
            "previous_hash": prev_hash,
            "facts": facts,
        }

        canonical_data = canonical_json(event_body)
        content_hash = sha256_text(canonical_data)

        # Cryptographic Ed25519 signature
        sig_bytes = self._private_key.sign(canonical_data.encode("utf-8"))

        record = {
            **event_body,
            "content_hash": content_hash,
            "signature": sig_bytes.hex(),
            "signer_public_key": self.public_key_hex,
        }
        self.chain.append(record)
        return record

    def verify_chain_integrity(self) -> bool:
        """
        Verify every link and signature in the provenance chain from genesis to head.
        """
        expected_prev = self.GENESIS_HASH
        for event in self.chain:
            if event["previous_hash"] != expected_prev:
                return False

            # Verify self hash
            body = {k: v for k, v in event.items() if k not in ("content_hash", "signature", "signer_public_key")}
            expected_hash = sha256_text(canonical_json(body))
            if expected_hash != event["content_hash"]:
                return False

            # Verify Ed25519 signature
            sig_hex = event.get("signature")
            pub_hex = event.get("signer_public_key")
            if not sig_hex or not pub_hex:
                return False

            try:
                pub_key = ed25519.Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex))
                pub_key.verify(bytes.fromhex(sig_hex), canonical_json(body).encode("utf-8"))
            except (InvalidSignature, ValueError, TypeError):
                return False

            expected_prev = event["content_hash"]
        return True


class NeuronVerificationAdapter:
    """
    Packages provenance chains, authorization decisions, and hardware facts
    into an independent OASA verification evidence package with real cryptographic proof.
    """

    PROFILE_URI = "oasa-profile://accelerator-neuron/v0.1"

    def generate_evidence(
        self,
        workload_uri: str,
        operation: str,
        authorization: Optional[Dict[str, Any]],
        provenance_chain: List[Dict[str, Any]],
        hardware_facts: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Build an independently verifiable OASA evidence artifact.
        Fails closed if authorization is missing or non-compliant.
        """
        hardware_facts = hardware_facts or {}
        chain_valid, sig_valid = self._verify_chain_and_signatures(provenance_chain)

        auth_decision = "deny"
        policy_ref = "policy://accelerator/deny-unspecified"
        if authorization and isinstance(authorization, dict):
            auth_decision = authorization.get("decision", "deny")
            policy_ref = authorization.get("policy_ref", "policy://accelerator/default")

        is_allowed = (auth_decision.lower() == "allow")
        is_conforming = chain_valid and sig_valid and is_allowed

        return {
            "platform": "sovereignstack-aws-neuron",
            "profile": self.PROFILE_URI,
            "workload": workload_uri,
            "operation": operation,
            "authorization": auth_decision,
            "policy_ref": policy_ref,
            "hardware": {
                "accelerator": "aws-neuron",
                "framework": hardware_facts.get("framework", "unknown"),
                "device_count": hardware_facts.get("device_count", 0),
                "generation": hardware_facts.get("hardware_generation", "unknown"),
                "instance_sku": hardware_facts.get("instance_sku", "unknown"),
            },
            "provenance": {
                "chain_valid": chain_valid,
                "entries": len(provenance_chain),
                "head_hash": provenance_chain[-1]["content_hash"] if provenance_chain else None,
                "head_signature": provenance_chain[-1]["signature"] if provenance_chain else None,
            },
            "evidence": {
                "integrity": "valid" if chain_valid else "corrupted",
                "signature": "valid" if sig_valid else "invalid",
                "policy": "compliant" if is_allowed else "non_compliant",
            },
            "conformance": {
                "core-0.1": "PASS" if is_conforming else "FAIL",
                "accelerator-neuron-0.1": "PASS" if is_conforming else "FAIL",
            },
        }

    def _verify_chain_and_signatures(self, chain: List[Dict[str, Any]]) -> Tuple[bool, bool]:
        if not chain:
            return True, True

        expected_prev = NeuronProvenanceRecorder.GENESIS_HASH
        for event in chain:
            if event.get("previous_hash") != expected_prev:
                return False, False

            body = {k: v for k, v in event.items() if k not in ("content_hash", "signature", "signer_public_key")}
            expected_hash = sha256_text(canonical_json(body))
            if expected_hash != event.get("content_hash"):
                return False, False

            # Verify signature
            sig_hex = event.get("signature")
            pub_hex = event.get("signer_public_key")
            if not sig_hex or not pub_hex:
                return True, False

            try:
                pub_key = ed25519.Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex))
                pub_key.verify(bytes.fromhex(sig_hex), canonical_json(body).encode("utf-8"))
            except Exception:
                return True, False

            expected_prev = event.get("content_hash")

        return True, True
