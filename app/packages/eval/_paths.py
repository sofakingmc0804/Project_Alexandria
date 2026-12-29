"""Shared path resolution helpers for Phase 7 evaluation modules."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Tuple


def resolve_job_dir(job_dir: str | Path) -> Tuple[Path, str]:
    """Resolve and validate a job directory and derive its non-empty job_id."""
    raw_path = Path(job_dir)
    job_path = raw_path.resolve()
    if not job_path.exists():
        print(f"Error: Job directory {job_dir} not found")
        sys.exit(1)
    if not job_path.is_dir():
        raise NotADirectoryError(f"Job path is not a directory: {job_path}")

    job_id = job_path.name
    if not job_id:
        raise ValueError(f"Cannot derive job_id from job_dir: {job_dir!r}")
    return job_path, job_id
