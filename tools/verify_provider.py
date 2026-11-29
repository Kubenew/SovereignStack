import base64
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from sign_provider import canonical_provider_payload


def verify_ed25519_signature(data: Dict[str, Any], provider: Dict[str, Any]) -> tuple[bool, str]:
    sig_field = provider.get("attestation", {}).get("registry_signature", "")
    if not sig_field.startswith("ed25519:"):
        return False, "Missing or malformed 'ed25519:' signature prefix."

    pub_b64 = data.get("registry_metadata", {}).get("trust_root_public_key_b64")
    if not pub_b64:
        return False, "Missing 'trust_root_public_key_b64' in registry_metadata."

    try:
        pub_key = Ed25519PublicKey.from_public_bytes(base64.b64decode(pub_b64))
        sig_bytes = base64.b64decode(sig_field.split(":", 1)[1])
        canonical_bytes = canonical_provider_payload(provider)
        pub_key.verify(sig_bytes, canonical_bytes)
        return True, "Valid Ed25519 Trust Root signature."
    except InvalidSignature:
        return False, "Cryptographic signature verification FAILED (tampered entry or wrong key)."
    except Exception as exc:
        return False, f"Signature verification error: {exc}"
