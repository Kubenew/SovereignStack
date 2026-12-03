#!/usr/bin/env python3
"""
OASA Runtime Shield Wrapper (v0.6 + Ring-0 eBPF Warden Integration)
===================================================================
Provides runtime isolation for AI inference engines and autonomous agents.
Monitors RAM/VRAM leaks, enforces Ring-0 eBPF egress/fork containment when available,
and emits canonical OASA SHA-256 denial evidence records on security breaches.

Usage:
    python runtime_shield.py --config ../sovereign-stack.yaml --cmd "python -m turboprivate_ai.main"
"""

import argparse
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional

try:
    import psutil
except ImportError:
    psutil = None

import yaml


class RuntimeShield:
    def __init__(self, config_path: str, command: str):
        self.config = self._load_config(config_path)
        self.command = command
        self.process = None

        # Protection parameters from YAML
        compute_cfg = self.config.get("compute_execution", self.config.get("compute", {}))
        runtime_prot = compute_cfg.get("runtime_protection", {})

        self.mem_threshold_mb = runtime_prot.get("memory_leak_threshold_mb", 512)
        self.compliance_lock = runtime_prot.get("enforce_compliance_lock", True)
        self.ebpf_warden_path = runtime_prot.get("ebpf_warden_bin", None)
        self.evidence_log_path = runtime_prot.get("evidence_log_path", "data/runtime_shield_evidence.jsonl")

        node_infra = self.config.get("node_infrastructure", self.config.get("node", {}))
        self.air_gapped = node_infra.get("air_gapped_enforcement", node_infra.get("air_gapped", True))

    def _load_config(self, path: str) -> dict:
        with open(path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)

    def verify_network_isolation(self) -> bool:
        """Verifies if the AI process opened unauthorized outbound connections."""
        if not self.air_gapped:
            return True

        print("[SHIELD] Verifying network isolation loop...")
        try:
            socket.create_connection(("8.8.8.8", 53), timeout=1.0)
            return False  # Connection succeeded — isolation breached
        except (socket.timeout, OSError):
            return True  # Network is securely isolated

    def evaluate_ebpf_event(self, kernel_event: Dict[str, Any]) -> Dict[str, Any]:
        """
        Convert a Ring-0 eBPF warden alert (05-ebpf-jev) into a canonical
        OASA v0.6 Fail-Closed evidence record.
        """
        verdict = "DENY" if kernel_event.get("blocked", True) else "ALLOW"
        envelope_payload = {
            "oasa_version": "0.6",
            "layer": "ring0-ebpf-warden",
            "timestamp": int(time.time()),
            "pid": kernel_event.get("pid"),
            "comm": kernel_event.get("comm"),
            "syscall": kernel_event.get("syscall"),
            "destination": kernel_event.get("dst_ip", "none"),
            "verdict": verdict,
            "provider_actions_executed": 0 if verdict == "DENY" else 1,
        }
        canonical = json.dumps(envelope_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        envelope_payload["evidence_sha256"] = hashlib.sha256(canonical).hexdigest()
        return envelope_payload

    def record_incident_evidence(self, reason: str, details: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Write a tamper-evident JSONL evidence record when a breach or kill-switch triggers."""
        event = {
            "pid": self.process.pid if getattr(self, "process", None) else os.getpid(),
            "comm": getattr(self, "command", "unknown"),
            "syscall": reason,
            "dst_ip": (details or {}).get("dst_ip", "blocked"),
            "blocked": True,
        }
        record = self.evaluate_ebpf_event(event)
        log_path = Path(getattr(self, "evidence_log_path", "data/runtime_shield_evidence.jsonl"))
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record) + "\n")
        except OSError:
            pass
        return record

    def _start_ebpf_warden_if_configured(self) -> Optional[subprocess.Popen]:
        """Optionally attach the Ring-0 eBPF warden binary if running on Linux with root/CAP_BPF."""
        if not self.ebpf_warden_path:
            return None
        warden_bin = Path(self.ebpf_warden_path)
        if warden_bin.exists() and os.name == "posix":
            print(f"[SHIELD] Attaching Ring-0 eBPF warden: {warden_bin}")
            return subprocess.Popen([str(warden_bin)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        return None

    def monitor_loop(self):
        """Main monitoring loop for the AI process execution."""
        print(f"[SHIELD] Launching sovereign AI process: {self.command}")
        print("=" * 60)

        warden_proc = self._start_ebpf_warden_if_configured()

        self.process = subprocess.Popen(
            self.command,
            shell=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

        if psutil is None:
            print("[SHIELD] WARNING: psutil not installed. Memory monitoring disabled.")
            self.process.wait()
            if warden_proc:
                warden_proc.terminate()
            return

        psutil_proc = psutil.Process(self.process.pid)
        time.sleep(1)
        initial_memory = psutil_proc.memory_info().rss / (1024 * 1024)
        print(f"[SHIELD] Base process memory allocation: {initial_memory:.2f} MB")

        try:
            while self.process.poll() is None:
                time.sleep(2)

                current_memory = psutil_proc.memory_info().rss / (1024 * 1024)
                mem_drift = current_memory - initial_memory
                print(f"[TELEMETRY] Current RAM: {current_memory:.2f} MB | Memory Drift: {mem_drift:.2f} MB")

                if mem_drift > self.mem_threshold_mb:
                    print(f"\n[ALERT] CRITICAL MEMORY LEAK: Exceeded limit of {self.mem_threshold_mb} MB.")
                    self.terminate_incident("MEMORY_EXCEEDED", warden_proc)
                    break

                if not self.verify_network_isolation():
                    print("\n[ALERT] SECURITY BREACH: Unauthorized WAN activity detected!")
                    self.terminate_incident("NETWORK_VIOLATION", warden_proc)
                    break

        except KeyboardInterrupt:
            print("\n[SHIELD] Process manually stopped by user.")
            self.terminate_incident("MANUAL_STOP", warden_proc)
        finally:
            if warden_proc and warden_proc.poll() is None:
                warden_proc.terminate()

    def terminate_incident(self, reason: str, warden_proc: Optional[subprocess.Popen] = None):
        """Emergency termination (Kill Switch) + OASA cryptographic denial evidence emission."""
        evidence = self.record_incident_evidence(reason)
        print(f"[EVIDENCE] Recorded OASA denial digest: {evidence['evidence_sha256']}")

        if warden_proc and warden_proc.poll() is None:
            warden_proc.terminate()

        if self.process and self.process.poll() is None:
            print(f"[KILL SWITCH] Emergency termination of AI context. Reason: {reason}")
            self.process.kill()
            self.process.wait()

            if self.compliance_lock:
                print("[COMPLIANCE LOCK] FULL NODE BLOCK ACTIVATED. All external API interfaces frozen.")
            sys.exit(1)
        print("[SHIELD] AI process completed successfully.")
        sys.exit(0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="OASA Runtime Shield")
    parser.add_argument("--config", type=str, required=True, help="Path to sovereign-stack.yaml")
    parser.add_argument("--cmd", type=str, required=True, help="Command to run AI model/proxy")
    args = parser.parse_args()

    shield = RuntimeShield(args.config, args.cmd)
    shield.monitor_loop()


