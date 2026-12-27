"""Offline validation demo for Project Alexandria configs and golden manifest.

Run from the repository root:
    python examples/run_validation_demo.py
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    steps = [
        ("Config validation", [sys.executable, str(ROOT / "scripts" / "validate_config.py")]),
        ("Foundation smoke test", [sys.executable, str(ROOT / "tests" / "test_pipeline_smoke.py")]),
        (
            "Golden manifest validation",
            [
                sys.executable,
                str(ROOT / "scripts" / "validate" / "validate_manifest.py"),
                str(ROOT / "examples" / "golden_output" / "manifest.json"),
            ],
        ),
    ]
    for label, cmd in steps:
        print(f"=== {label} ===")
        proc = subprocess.run(cmd, cwd=ROOT, text=True)
        if proc.returncode != 0:
            print(f"FAILED: {label} (rc={proc.returncode})", file=sys.stderr)
            return proc.returncode
    print("\nALL VALIDATION DEMO CHECKS PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
