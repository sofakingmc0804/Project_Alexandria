"""Unit tests for promo segment selection and promo clip extraction."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.packages.exporters.promo_clipper import (
    extract_promo_clips,
    select_promo_segments,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _subprocess_env() -> dict[str, str]:
    env = os.environ.copy()
    env["ALEXANDRIA_GUARD_SKIP"] = "1"
    return env


def test_select_promo_segments_backfill_terminates_with_duplicate_segments() -> None:
    script = (
        "import json\n"
        "from app.packages.exporters.promo_clipper import select_promo_segments\n"
        "segments = [\n"
        "    {'id': 'seg_dup', 'start_ms': 0, 'end_ms': 60000, 'text': 'hello world'}\n"
        "    for _ in range(40)\n"
        "]\n"
        "selected = select_promo_segments(segments, count=4)\n"
        "indices = [[id(s) for s in segments].index(id(sel)) for sel in selected]\n"
        "print(json.dumps(indices))\n"
    )
    try:
        proc = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(REPO_ROOT),
            env=_subprocess_env(),
            capture_output=True,
            text=True,
            timeout=3,
        )
    except subprocess.TimeoutExpired:
        pytest.fail("select_promo_segments hung in fallback backfill loop")

    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == [0, 32, 16, 1]


def test_select_promo_segments_diversity_and_backfill_order() -> None:
    segments_30 = [
        {
            "id": f"seg_{i:02d}",
            "start_ms": i * 60000,
            "end_ms": (i + 1) * 60000,
            "text": "hello world",
        }
        for i in range(30)
    ]
    selected_3 = select_promo_segments(segments_30, count=3)
    assert [seg["id"] for seg in selected_3] == ["seg_00", "seg_24", "seg_12"]

    segments_40 = [
        {
            "id": f"seg_{i:02d}",
            "start_ms": i * 60000,
            "end_ms": (i + 1) * 60000,
            "text": "hello world",
        }
        for i in range(40)
    ]
    selected_4 = select_promo_segments(segments_40, count=4)
    assert [seg["id"] for seg in selected_4] == ["seg_00", "seg_32", "seg_16", "seg_01"]


def test_select_promo_segments_edge_counts() -> None:
    segments = [
        {
            "id": f"seg_{i:02d}",
            "start_ms": i * 30000,
            "end_ms": (i + 1) * 30000,
            "text": "sample segment text",
        }
        for i in range(5)
    ]

    assert select_promo_segments([], count=3) == []
    assert select_promo_segments(segments, count=0) == []
    assert select_promo_segments(segments, count=-1) == []
    assert len(select_promo_segments(segments, count=10)) == 5


def test_extract_promo_clips_cli_terminates_with_duplicate_segments(
    tmp_path: Path,
) -> None:
    job_dir = tmp_path / "dup_job"
    job_dir.mkdir(parents=True)
    segments = [
        {
            "id": "seg_dup",
            "start_ms": 0,
            "end_ms": 60000,
            "text": "Repeated highlight clip transcript.",
        }
        for _ in range(40)
    ]
    (job_dir / "segments.json").write_text(
        json.dumps({"job_id": "dup_job", "segments": segments}),
        encoding="utf-8",
    )

    try:
        proc = subprocess.run(
            [
                sys.executable,
                str(REPO_ROOT / "app" / "packages" / "exporters" / "promo_clipper.py"),
                str(job_dir),
                "4",
            ],
            cwd=str(REPO_ROOT),
            env=_subprocess_env(),
            capture_output=True,
            text=True,
            timeout=3,
        )
    except subprocess.TimeoutExpired:
        pytest.fail("promo_clipper.py CLI hung in fallback backfill loop")

    assert proc.returncode == 0, proc.stderr
    promo_dir = job_dir / "promos"
    manifest_path = promo_dir / "promo_manifest.json"
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["job_id"] == "dup_job"
    assert manifest["promo_count"] == 4
    assert [p["promo_id"] for p in manifest["promos"]] == [
        "promo_01",
        "promo_02",
        "promo_03",
        "promo_04",
    ]
    for i in range(1, 5):
        txt = promo_dir / f"promo_{i:02d}.txt"
        wav = promo_dir / f"promo_{i:02d}.wav"
        assert txt.read_text(encoding="utf-8") == "Repeated highlight clip transcript."
        assert wav.is_file()


def test_extract_promo_clips_writes_manifest_for_distinct_segments(
    tmp_path: Path,
) -> None:
    job_dir = tmp_path / "sample_job"
    job_dir.mkdir(parents=True)
    segments = [
        {
            "id": f"seg_{i:02d}",
            "start_ms": i * 50000.0,
            "end_ms": (i + 1) * 50000.0,
            "text": f"Segment {i} discussing machine learning and neural networks.",
        }
        for i in range(3)
    ]
    (job_dir / "segments.json").write_text(
        json.dumps({"job_id": "sample_job", "segments": segments}),
        encoding="utf-8",
    )

    extract_promo_clips(str(job_dir), promo_count=3)

    promo_dir = job_dir / "promos"
    manifest = json.loads((promo_dir / "promo_manifest.json").read_text(encoding="utf-8"))
    assert manifest["job_id"] == "sample_job"
    assert manifest["promo_count"] == 3
    assert len(manifest["promos"]) == 3
    for promo in manifest["promos"]:
        assert (promo_dir / promo["transcript_file"]).read_text(encoding="utf-8") == promo["text"]
        assert (promo_dir / promo["audio_file"]).is_file()


def test_extract_promo_clips_resolves_dot_and_parent_traversal_job_dirs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    nested_dir = tmp_path / "episode_42" / "nested"
    nested_dir.mkdir(parents=True)
    job_dir = tmp_path / "episode_42"
    segments = [
        {
            "id": "seg_00",
            "start_ms": 0.0,
            "end_ms": 45000.0,
            "text": "Highlight clip discussing distributed systems and fault tolerance.",
        }
    ]
    (job_dir / "segments.json").write_text(
        json.dumps({"job_id": "episode_42", "segments": segments}),
        encoding="utf-8",
    )

    monkeypatch.chdir(job_dir)
    extract_promo_clips(".", promo_count=1)
    manifest_dot = json.loads((job_dir / "promos" / "promo_manifest.json").read_text(encoding="utf-8"))
    assert manifest_dot["job_id"] == "episode_42"

    monkeypatch.chdir(tmp_path)
    extract_promo_clips("episode_42/nested/..", promo_count=1)
    manifest_parent = json.loads((job_dir / "promos" / "promo_manifest.json").read_text(encoding="utf-8"))
    assert manifest_parent["job_id"] == "episode_42"


def test_extract_promo_clips_rejects_filesystem_root_job_dir(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="job_id"):
        extract_promo_clips(tmp_path.anchor, promo_count=1)
