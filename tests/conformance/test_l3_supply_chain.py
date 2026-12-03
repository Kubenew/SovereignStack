import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from oasa_l3_supply_chain import SupplyChainAttestor


def test_l3_supply_chain_passes_valid_gguf_and_sass(tmp_path: Path) -> None:
    """
    OASA L3 Requirement: Model weights (GGUF) and GPU kernel binaries (SASS)
    must match their signed SHA-256 manifest before certification.
    """
    model_file = tmp_path / "qwen35-moe-q4k.gguf"
    sass_file = tmp_path / "kernels_sm86.sass.bin"
    model_file.write_bytes(b"GGUF-MOCK-WEIGHTS-HEADER-V3")
    sass_file.write_bytes(b"SASS-SM86-VERIFIED-INSTRUCTIONS")

    manifest = {
        model_file.name: hashlib.sha256(model_file.read_bytes()).hexdigest(),
        sass_file.name: hashlib.sha256(sass_file.read_bytes()).hexdigest(),
    }
    manifest_path = tmp_path / "ggml-sha256.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    attestor = SupplyChainAttestor()
    report = attestor.verify_artifacts(manifest_path, [model_file, sass_file])

    assert report["oasa_level"] == "L3"
    assert report["supply_chain_verified"] is True
    assert report["artifacts"][model_file.name]["status"] == "PASS"
    assert report["artifacts"][sass_file.name]["status"] == "PASS"


def test_l3_supply_chain_detects_tampered_kernel_binary(tmp_path: Path) -> None:
    """
    OASA L3 Requirement: Any modification to GPU SASS binaries or weights
    must fail supply-chain verification immediately.
    """
    sass_file = tmp_path / "kernels_sm89.sass.bin"
    sass_file.write_bytes(b"ORIGINAL-VERIFIED-SASS")

    manifest = {
        sass_file.name: hashlib.sha256(b"ORIGINAL-VERIFIED-SASS").hexdigest(),
    }
    manifest_path = tmp_path / "ggml-sha256.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    # Simulate tampered binary on neocloud node
    sass_file.write_bytes(b"TAMPERED-EXFIL-KERNEL")

    attestor = SupplyChainAttestor()
    report = attestor.verify_artifacts(manifest_path, [sass_file])

    assert report["supply_chain_verified"] is False
    assert report["artifacts"][sass_file.name]["status"] == "FAIL"
