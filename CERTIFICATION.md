# SovereignStack Certification Program

**Version:** 1.0

## Certification Levels

- **OASA Compatible** (L0-L1)
- **OASA Verified** (L2)
- **OASA Certified** (L3+)

## Badge Usage Rules

- Must pass automated conformance suite
- Badges expire annually
- Revocation possible for non-compliance

See [CONFORMANCE.md](CONFORMANCE.md) for full details.

---

## Conformance vs. Commercial Certification Tiers

SovereignStack separates open protocol adoption from commercial trust verification:

### 1. OASA-Conformant (Free / Self-Attested)

- **Who it is for:** Open-source projects, internal enterprise teams, and neoclouds evaluating OASA.
- **Requirements:** Run `python tools/oasa_conformance.py` against a declared profile (e.g., `core/0.1`) and achieve `PASS` across all normative vectors.
- **Rights:** May state that the software or deployment is *"OASA-Conformant (Self-Tested)"*. Does not include listing in the official Trust Registry or cryptographic root signing.

### 2. OASA-Certified Provider (Commercial / Annual License)

- **Who it is for:** Commercial neoclouds, sovereign cloud operators, and managed AI infrastructure vendors bidding on regulated RFPs.
- **Requirements:**
  1. Pass the full OASA Conformance Suite on live production infrastructure (`target://k8s`, `target://slurm`, `target://morpheus`, or `target://neuron`).
  2. Complete an independent verification audit of key management (`ss-kas`), jurisdictional boundary enforcement (`ss-jurisdiction`), and tamper-evident logging.
  3. Execute the **OASA Trademark & Trust Root Agreement**.
- **Benefits:**
  - Cryptographic signing of the provider's identity key into the official **OASA Trust Registry ([REGISTRY.md](REGISTRY.md) / `ss-registry`)**.
  - Right to use the official **"OASA-Certified Sovereign Infrastructure"** badge in enterprise RFPs and marketing.
  - Priority integration support and enterprise lead referrals.

