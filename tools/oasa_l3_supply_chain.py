import hashlib
import json
from pathlib import Path
from typing import Dict, List

class SupplyChainAttestor:
    """
    OASA L3 Supply Chain Verification:
    Validates GGUF model weight digests and SM86/SM89 GPU SASS kernel binaries
    before issuing an OASA-Certified L3 attestation.
    """

    @staticmethod
    def sha256_file(path: Path) -> str:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()

    def verify_artifacts(self, manifest_path: Path, artifacts: List[Path]) -> Dict[str, object]:
        expected: Dict[str, str] = json.loads(manifest_path.read_text(encoding="utf-8"))
        results = {}
        all_passed = True

        for artifact in artifacts:
            name = artifact.name
            if not artifact.exists() or name not in expected:
                results[name] = {"status": "FAIL", "reason": "Missing artifact or manifest entry"}
                all_passed = False
                continue

            actual_hash = self.sha256_file(artifact)
            matched = actual_hash == expected[name]
            results[name] = {
                "status": "PASS" if matched else "FAIL",
                "expected_sha256": expected[name],
                "actual_sha256": actual_hash,
            }
            if not matched:
                all_passed = False

        return {
            "oasa_level": "L3",
            "supply_chain_verified": all_passed,
            "artifacts": results,
        }
