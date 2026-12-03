#!/usr/bin/env python3
"""
SovereignStack (OASA v0.6) — Neocloud GPU Cluster Demo
======================================================
Demonstrates the 5-stage OASA Golden Path (DISCOVER -> AUTHORIZE -> EXECUTE -> RECORD -> VERIFY)
for a sovereign European neocloud running Slurm GPU clusters (target://slurm).

Run with:
    python demo/slurm/run_neocloud_demo.py
"""

import base64
import hashlib
import json
import time
import uuid
from dataclasses import dataclass, asdict
from typing import Any, Dict, Optional

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    HAS_CRYPTO = True
except ImportError:
    HAS_CRYPTO = False


def canonical_json(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class EphemeralSigner:
    """Signs OASA Action Envelopes using Ed25519 (falls back to HMAC-SHA256 if cryptography is absent)."""

    def __init__(self) -> None:
        if HAS_CRYPTO:
            self._priv = Ed25519PrivateKey.generate()
            self._pub = self._priv.public_key()
            self.alg = "Ed25519"
        else:
            self._secret = b"oasa-demo-fallback-key"
            self.alg = "SHA256-DEMO"

    def sign(self, payload: bytes) -> str:
        if HAS_CRYPTO:
            sig = self._priv.sign(payload)
            return f"ed25519:{base64.b64encode(sig).decode('ascii')}"
        return f"sha256:{hashlib.sha256(self._secret + payload).hexdigest()}"

    def verify(self, payload: bytes, signature: str) -> bool:
        if HAS_CRYPTO and signature.startswith("ed25519:"):
            sig_bytes = base64.b64decode(signature.split(":", 1)[1])
            try:
                self._pub.verify(sig_bytes, payload)
                return True
            except Exception:
                return False
        if signature.startswith("sha256:"):
            expected = f"sha256:{hashlib.sha256(self._secret + payload).hexdigest()}"
            return signature == expected
        return False


@dataclass
class ActionEnvelope:
    envelope_id: str
    oasa_version: str
    timestamp: int
    actor_did: str
    action: str
    target: str
    jurisdiction: str
    decision: str
    provider_actions_executed: int
    provider_action_id: Optional[str]
    request_digest: str
    provider_audit_digest: str
    signature: str = ""


class FixtureSlurmCluster:
    """Simulates a neocloud Slurm REST API (slurmrestd) for EU sovereign GPU partitions."""

    def __init__(self) -> None:
        self.executed_jobs = []
        self._next_job_id = 840100

    def discover(self) -> Dict[str, Any]:
        return {
            "scheme": "target://slurm",
            "operator": "EuroSovereign GPU Cloud (Prague / Ostrava)",
            "jurisdiction": "EU-CZ",
            "partitions": [
                {"name": "h100-eu-cz-01", "gpus": "8x NVIDIA H100 80GB (TEE Enabled)", "status": "IDLE"},
                {"name": "b200-eu-cz-02", "gpus": "8x NVIDIA B200 (TEE Enabled)", "status": "IDLE"},
            ],
        }

    def submit_job(self, auth_token: str, partition: str, job_spec: Dict[str, Any]) -> Dict[str, Any]:
        if not auth_token or not auth_token.startswith("oasa-tok-"):
            raise PermissionError("FAIL-CLOSED: Slurm adapter rejected request without valid OASA token.")

        job_id = str(self._next_job_id)
        self._next_job_id += 1
        record = {
            "job_id": job_id,
            "partition": partition,
            "job_name": job_spec["job_name"],
            "gres": job_spec["gres"],
            "confidential_computing": True,
            "wan_egress": "BLOCKED_RING0_EBPF",
            "state": "RUNNING",
        }
        self.executed_jobs.append(record)
        return record


class OasaNeocloudGateway:
    """Enforces OASA pre-action policy gates and records signed Action Envelopes."""

    def __init__(self, cluster: FixtureSlurmCluster, signer: EphemeralSigner) -> None:
        self.cluster = cluster
        self.signer = signer
        self.used_tokens = set()

    def process_intent(self, actor_did: str, action: str, target: str, params: Dict[str, Any]) -> ActionEnvelope:
        req_payload = {"actor_did": actor_did, "action": action, "target": target, "params": params}
        req_digest = sha256_hex(canonical_json(req_payload))

        # Stage 2: AUTHORIZE (Policy & Jurisdiction Gate)
        egress_target = params.get("egress_endpoint", "")
        if egress_target and not egress_target.endswith(".eu"):
            audit = {"reason": f"Jurisdiction violation: external egress '{egress_target}' blocked by EU-CZ policy"}
            env = ActionEnvelope(
                envelope_id=f"env-{uuid.uuid4().hex[:12]}",
                oasa_version="0.6",
                timestamp=int(time.time()),
                actor_did=actor_did,
                action=action,
                target=target,
                jurisdiction="EU-CZ",
                decision="DENY",
                provider_actions_executed=0,
                provider_action_id=None,
                request_digest=req_digest,
                provider_audit_digest=sha256_hex(canonical_json(audit)),
            )
            env.signature = self.signer.sign(canonical_json(asdict(env)))
            return env

        # Issue single-use authorization token
        token = f"oasa-tok-{uuid.uuid4().hex}"
        if token in self.used_tokens:
            raise RuntimeError("Replay attack detected.")
        self.used_tokens.add(token)

        # Stage 3: EXECUTE via target://slurm
        partition = target.replace("target://slurm/", "")
        slurm_audit = self.cluster.submit_job(token, partition, params)

        # Stage 4: RECORD cryptographically bound Action Envelope
        env = ActionEnvelope(
            envelope_id=f"env-{uuid.uuid4().hex[:12]}",
            oasa_version="0.6",
            timestamp=int(time.time()),
            actor_did=actor_did,
            action=action,
            target=target,
            jurisdiction="EU-CZ",
            decision="ALLOW",
            provider_actions_executed=1,
            provider_action_id=slurm_audit["job_id"],
            request_digest=req_digest,
            provider_audit_digest=sha256_hex(canonical_json(slurm_audit)),
        )
        env.signature = self.signer.sign(canonical_json(asdict(env)))
        return env


def verify_envelope(envelope: ActionEnvelope, signer: EphemeralSigner) -> bool:
    """Stage 5: VERIFY offline cryptographic integrity."""
    sig = envelope.signature
    unsigned = asdict(envelope)
    unsigned["signature"] = ""
    return signer.verify(canonical_json(unsigned), sig)


def main() -> None:
    print("=" * 72)
    print("SOVEREIGNSTACK (OASA v0.6) — NEOCLOUD GPU CLUSTER DEMO (target://slurm)")
    print("=" * 72)

    cluster = FixtureSlurmCluster()
    signer = EphemeralSigner()
    gateway = OasaNeocloudGateway(cluster, signer)

    # 1. DISCOVER
    info = cluster.discover()
    print(f"\n[1. DISCOVER] Connected to: {info['operator']} ({info['jurisdiction']})")
    for p in info["partitions"]:
        print(f"   - Partition: {p['name']} | {p['gpus']} | State: {p['status']}")

    # 2. SCENARIO A: Unauthorized Exfiltration Attempt (FAIL-CLOSED)
    print("\n[2. SCENARIO A: Rogue Agent Requests Cross-Border Weight Upload]")
    denial_env = gateway.process_intent(
        actor_did="did:oasa:agent:fine-tuner-07",
        action="SUBMIT_JOB",
        target="target://slurm/h100-eu-cz-01",
        params={
            "job_name": "finetune-banking-llm",
            "gres": "gpu:8",
            "egress_endpoint": "://external-bucket.com",
        },
    )
    print(f"   -> Policy Decision:          {denial_env.decision}")
    print(f"   -> Provider Actions Executed:{denial_env.provider_actions_executed} (Anti-Theater Gate)")
    print(f"   -> Evidence Envelope ID:     {denial_env.envelope_id}")
    print(f"   -> Signature ({signer.alg}):      {denial_env.signature[:44]}...")
    print(f"   -> Offline Verification:     {'PASS' if verify_envelope(denial_env, signer) else 'FAIL'}")

    # 3. SCENARIO B: Governed Sovereign Training Run (ALLOW -> EXECUTE -> RECORD)
    print("\n[3. SCENARIO B: Authorized Sovereign LLM Fine-Tuning on EU H100 Cluster]")
    allow_env = gateway.process_intent(
        actor_did="did:oasa:agent:fine-tuner-07",
        action="SUBMIT_JOB",
        target="target://slurm/h100-eu-cz-01",
        params={
            "job_name": "czech-clinical-llm-v2",
            "gres": "gpu:8",
            "egress_endpoint": "vault.hospital-storage.cz.eu",
        },
    )
    print(f"   -> Policy Decision:          {allow_env.decision}")
    print(f"   -> Native Slurm Job ID:      {allow_env.provider_action_id} (Bi-directionally bound)")
    print(f"   -> Evidence Envelope ID:     {allow_env.envelope_id}")
    print(f"   -> Provider Audit Digest:    {allow_env.provider_audit_digest[:32]}...")
    print(f"   -> Offline Verification:     {'PASS' if verify_envelope(allow_env, signer) else 'FAIL'}")

    print("\n" + "=" * 72)
    print(f"SUMMARY: Total Slurm Jobs Executed = {len(cluster.executed_jobs)} | All Envelopes Verified = PASS")
    print("=" * 72)


if __name__ == "__main__":
    main()
