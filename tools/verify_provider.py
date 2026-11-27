import argparse
import datetime
import json
import sys
from pathlib import Path
from typing import Any, Dict

try:
    import yaml
except ImportError:
    yaml = None


def load_registry(registry_path: Path) -> Dict[str, Any]:
    if not registry_path.exists():
        raise FileNotFoundError(f"Registry file not found: {registry_path}")
    raw = registry_path.read_text(encoding="utf-8")
    if yaml is not None:
        return yaml.safe_load(raw)
    raise RuntimeError("PyYAML is required: pip install pyyaml")


def verify_provider(registry_path: Path, provider_id: str) -> Dict[str, Any]:
    data = load_registry(registry_path)
    providers = data.get("providers", [])
    match = next((p for p in providers if p.get("provider_id") == provider_id), None)

    if not match:
        return {
            "verified": False,
            "provider_id": provider_id,
            "reason": "Provider ID not found in OASA Trust Registry.",
        }

    attestation = match.get("attestation", {})
    expires_str = attestation.get("expires_at")
    today = datetime.date.today().isoformat()

    if expires_str and expires_str < today:
        return {
            "verified": False,
            "provider_id": provider_id,
            "status": match.get("status"),
            "reason": f"Attestation expired on {expires_str}.",
        }

    status = match.get("status", "UNKNOWN")
    sig = attestation.get("registry_signature", "")

    if status == "OASA-CERTIFIED" and (not sig or sig.startswith("unsigned")):
        return {
            "verified": False,
            "provider_id": provider_id,
            "status": status,
            "reason": "OASA-CERTIFIED status requires a valid cryptographic root signature.",
        }

    return {
        "verified": True,
        "provider_id": provider_id,
        "name": match.get("name"),
        "jurisdiction": match.get("jurisdiction"),
        "status": status,
        "certification_level": match.get("certification_level"),
        "profiles_passed": [p.get("profile") for p in match.get("profiles_passed", [])],
        "supported_adapters": match.get("supported_adapters", []),
        "expires_at": expires_str,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify an OASA Trust Registry provider.")
    parser.add_argument("--provider", required=True, help="Provider ID from registry/providers.yaml")
    parser.add_argument(
        "--registry",
        default="registry/providers.yaml",
        help="Path to providers.yaml (default: registry/providers.yaml)",
    )
    args = parser.parse_args()

    result = verify_provider(Path(args.registry), args.provider)
    print(json.dumps(result, indent=2))
    sys.exit(0 if result["verified"] else 1)


if __name__ == "__main__":
    main()
