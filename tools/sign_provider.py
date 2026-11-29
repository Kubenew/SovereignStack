import argparse
import base64
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict

import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def canonical_provider_payload(provider: Dict[str, Any]) -> bytes:
    """
    Create deterministic canonical JSON of a provider entry excluding the signature itself.
    """
    payload = {
        "provider_id": provider["provider_id"],
        "name": provider["name"],
        "organization": provider["organization"],
        "jurisdiction": provider["jurisdiction"],
        "status": provider["status"],
        "certification_level": provider["certification_level"],
        "profiles_passed": provider.get("profiles_passed", []),
        "supported_adapters": provider.get("supported_adapters", []),
        "hardware_attestation": provider.get("hardware_attestation", {}),
        "issued_at": provider["attestation"]["issued_at"],
        "expires_at": provider["attestation"]["expires_at"],
        "evidence_digest_sha256": provider["attestation"]["evidence_digest_sha256"],
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def generate_keypair(priv_path: Path, pub_path: Path) -> None:
    """Generate a new Ed25519 OASA Trust Root keypair."""
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key()

    priv_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_raw = public_key.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    pub_b64 = base64.b64encode(pub_raw).decode("ascii")

    priv_path.write_bytes(priv_pem)
    pub_path.write_text(pub_b64 + "\n", encoding="utf-8")
    print(f"Generated private key: {priv_path} (KEEP SECRET - DO NOT COMMIT)")
    print(f"Generated public key (Base64): {pub_path} -> {pub_b64}")


def sign_provider(registry_path: Path, provider_id: str, priv_path: Path, evidence_file: Path | None) -> None:
    """Sign a provider record in registry/providers.yaml using the OASA root private key."""
    if not priv_path.exists():
        raise FileNotFoundError(f"Private key not found: {priv_path}")

    private_key = serialization.load_pem_private_key(priv_path.read_bytes(), password=None)
    if not isinstance(private_key, Ed25519PrivateKey):
        raise TypeError("Key must be an Ed25519 private key.")

    data = yaml.safe_load(registry_path.read_text(encoding="utf-8"))
    providers = data.get("providers", [])
    match = next((p for p in providers if p.get("provider_id") == provider_id), None)

    if not match:
        raise ValueError(f"Provider '{provider_id}' not found in {registry_path}")

    if evidence_file:
        if not evidence_file.exists():
            raise FileNotFoundError(f"Evidence bundle not found: {evidence_file}")
        digest = hashlib.sha256(evidence_file.read_bytes()).hexdigest()
        match["attestation"]["evidence_digest_sha256"] = digest

    canonical_bytes = canonical_provider_payload(match)
    signature_bytes = private_key.sign(canonical_bytes)
    signature_b64 = base64.b64encode(signature_bytes).decode("ascii")

    match["attestation"]["registry_signature"] = f"ed25519:{signature_b64}"

    # Embed root public key in registry_metadata if not already present
    pub_raw = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    data.setdefault("registry_metadata", {})["trust_root_public_key_b64"] = base64.b64encode(pub_raw).decode("ascii")

    registry_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    print(f"Successfully signed '{provider_id}' in {registry_path}")
    print(f"Signature: ed25519:{signature_b64}")


def main() -> None:
    parser = argparse.ArgumentParser(description="OASA Trust Registry Ed25519 Signing Tool")
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("keygen", help="Generate OASA Trust Root Ed25519 keypair")
    gen.add_argument("--priv", default=".oasa_root_private.pem", help="Output private key path (gitignored)")
    gen.add_argument("--pub", default="registry/oasa_root_public.b64", help="Output public key path")

    sign = sub.add_parser("sign", help="Cryptographically sign a provider in registry/providers.yaml")
    sign.add_argument("--provider", required=True, help="Provider ID to sign")
    sign.add_argument("--priv", default=".oasa_root_private.pem", help="Path to OASA root private key")
    sign.add_argument("--registry", default="registry/providers.yaml", help="Path to providers.yaml")
    sign.add_argument("--evidence", default=None, help="Optional conformance report/bundle file to hash")

    args = parser.parse_args()
    if args.command == "keygen":
        generate_keypair(Path(args.priv), Path(args.pub))
    elif args.command == "sign":
        evidence_path = Path(args.evidence) if args.evidence else None
        sign_provider(Path(args.registry), args.provider, Path(args.priv), evidence_path)


if __name__ == "__main__":
    main()
