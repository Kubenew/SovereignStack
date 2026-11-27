# OASA Conformance Test Suite & Certification Program

**Version:** 2026.1  
**Status:** Specification v1 (Aligned with OASA v0.6)  
**License:** Apache-2.0

---

> **⚠️ Implementation Status**
>
> This document defines the OASA Conformance **specification and framework**.
> It describes the requirements, test methodology, and badge system for
> certification across both autonomous action governance (`core-0.1`) and
> sovereign inference runtimes (`inference-0.1`).
>
> **No commercial provider has yet been independently certified at any level.**
>
> The SovereignStack reference node passes all 16 automated tests for the
> `core-0.1` conformance profile. See
> [registry/components.yaml](registry/components.yaml),
> [registry/claims.yaml](registry/claims.yaml), and
> [registry/providers.yaml](registry/providers.yaml) for current status.

---

## Overview

The OASA Conformance Test Suite defines a three-tier certification program for sovereign AI infrastructure and neocloud providers. It provides automated validation, offline-verifiable cryptographic proofs, and a recognized badge system—enabling enterprises to select, deploy, and audit OASA-compliant GPU clouds with confidence.

### Supported Conformance Profiles

1. **`core-0.1` (Governed Autonomous Actions):** Pre-action authorization tokens, fail-closed policy gates (`Provider actions executed: 0` on denial), `target://` adapters (`k8s`, `slurm`, `morpheus`), and Ed25519-signed Action Envelopes.
2. **`inference-0.1` (Sovereign Inference Runtime):** OpenAI-compatible inference endpoints, compliance lock enforcement, hardware root-of-trust binding (TPM 2.0 or GPU Confidential Computing), and volatile in-memory ingestion.

### The Evidence Traceability Chain

```text
CLAIM ─► PROFILE REQUIREMENT ─► TEST VECTOR ─► IMPLEMENTATION ─► SECURITY TEST ─► CI RUN ─► SIGNED EVIDENCE
```

---

## Certification Levels

| Level | Name | Target Audience | Key Requirements | Badge |
|-------|------|-----------------|------------------|-------|
| **L1** | OASA Compatible | Startups, Developers, Open-Source | `core-0.1` 16/16 pass OR OpenAI-compatible API + air-gap config + valid manifest | ![OASA L1](badges/oasa-l1.svg) |
| **L2** | OASA Verified | Mid-size Enterprises, Regional Clouds | L1 + Fail-closed compliance lock, TPM 2.0 / GPU TEE binding, volatile ingestion, append-only audit logs | ![OASA L2](badges/oasa-l2.svg) |
| **L3** | OASA Certified | Neocloud Providers, Regulated Enterprises, Gov | L2 + Merkle-tree/Ed25519 audit envelopes, supply chain signing (Cosign/SBOM), third-party review, Trust Registry listing | ![OASA L3](badges/oasa-l3.svg) |

### Badge Usage Rules

- Badges must link to the official OASA registry entry in `registry/providers.yaml`
- Badges must not be modified (color, shape, proportions)
- Commercial L3 badges expire annually and require automated re-testing
- Misuse results in cryptographic revocation and public notice

---

## Level 1: OASA Compatible

### Requirements

1. **Protocol Conformance (`core-0.1` or `inference-0.1`)**
   - **Action Governance (`core-0.1`):** Pass all 16 normative tests in `tools/oasa_conformance.py --profile profiles/core/0.1.yaml`.
   - **Inference Runtime (`inference-0.1`):** Expose an OpenAI-compatible `/v1/chat/completions` endpoint returning valid completions.
2. **Air-Gap & Egress Control**
   - Provide configuration to disable WAN egress and include Kubernetes `NetworkPolicy` or firewall rules.
3. **Manifest & Documentation**
   - Include a valid `sovereign-stack.yaml` manifest passing schema validation and deployment instructions.

### Automated Tests

```bash
# Core v0.6 Action Governance Conformance (16/16)
python tools/oasa_conformance.py --profile profiles/core/0.1.yaml

# Schema & Inference Validation
python tools/validate_compliance.py sovereign-stack.yaml
python tools/sovereign_stack.py validate sovereign-stack.yaml
```

### Badge Snippet

```markdown
![OASA Compatible](https://githubusercontent.com)
```

---

## Level 2: OASA Verified

### Requirements (all L1, plus)

1. **Fail-Closed Compliance Lock**
   - Unauthorized autonomous actions or inference requests without `oasa_compliance_lock: true` must be rejected prior to provider execution (`Provider actions executed: 0`).
   - Must never fall back to external non-sovereign APIs.
2. **Hardware Root of Trust (TPM 2.0 or GPU Confidential Computing)**
   - Must bind encryption keys to hardware attestation via **TPM 2.0** (`/dev/tpm0` / Windows TPM) **OR** hardware Confidential Computing enclaves (**NVIDIA Hopper/Blackwell TEE**, **AMD SEV-SNP**, or **Intel TDX**).
   - Must refuse to start if hardware attestation fails.
3. **Volatile Ingestion & Runtime Protection**
   - Sensitive prompts and documents must be processed in-memory without writing plaintext temporary files to disk.
   - Runtime shield must monitor memory thresholds and block unauthorized egress.
4. **Tamper-Evident Audit Logging**
   - Every action and request must be logged with trace ID, actor DID, and compliance status (configurable retention, minimum 365 days recommended).

### Automated Tests

```bash
python -m pytest tests/conformance/ -v --level L2
python tools/sovereign_stack.py validate sovereign-stack.yaml --audit-host
```

### Badge Snippet

```markdown
![OASA Verified](https://githubusercontent.com)
```

---

## Level 3: OASA Certified

### Requirements (all L1 + L2, plus)

1. **Cryptographic Action Envelopes & Merkle Audit Logs**
   - Every governed action must produce a signed Ed25519 **Action Envelope** bi-directionally bound to native provider task IDs (`provider_action_id`) and chained via cryptographic hash pointers.
   - Must support offline verification via CLI (`oasa-cli verify`).
2. **Supply Chain Security**
   - Container images signed with Cosign (Sigstore) + SPDX/CycloneDX SBOM.
   - Model weights verified via SHA-256 hashes against signed manifests.
3. **Independent Security Review & Reference Architecture**
   - Completed third-party security review and documented vulnerability disclosure process.
   - Published reference architecture (Helm chart or Terraform module) with GPU throughput/latency benchmarks.

### Certification Process & Fee Structure

1. **Submit** automated conformance reports (`core-0.1` and/or `inference-0.1`) and SBOM/audit artifacts.
2. **Undergo** verification review by the OASA Technical Steering Committee.
3. **Select Tier & Execute Agreement:**
   - **Open-Source / Non-Profit Tier:** €500 – €2,000 / year (covers infrastructure and registry maintenance).
   - **Commercial Neocloud / Enterprise Provider Tier:** €5,000 – €15,000 / year (includes cryptographic root signing in `registry/providers.yaml`, official RFP attestation package, and priority integration support).
4. **Receive** signed JSON attestation, official L3 badge, and Trust Registry listing (renewed annually).

### Badge Snippet

```markdown
![OASA Certified](https://githubusercontent.com)
```


