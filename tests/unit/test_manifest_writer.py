"""Unit tests for schema-compliant export manifest generation."""

from __future__ import annotations

import json
import subprocess
import sys
import wave
from pathlib import Path

import pytest

from app.packages.exporters import manifest_writer
from scripts.validate.validate_manifest import validate_manifest


REPO_ROOT = Path(__file__).resolve().parents[2]


def _write_wav(path: Path, frames: int = 1600, rate: int = 16000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\x00\x00" * frames)


def test_create_manifest_passes_schema_and_validator(tmp_path: Path) -> None:
    job_dir = tmp_path / "job_valid"
    export_dir = tmp_path / "dist" / "job_valid"
    job_dir.mkdir(parents=True)

    (job_dir / "outline.yaml").write_text(
        "title: Alexandria Demo\ndescription: Grounded episode\nlanguage: en\n",
        encoding="utf-8",
    )
    (job_dir / "qc_report.json").write_text(
        json.dumps({"job_id": "job_valid", "passed": True, "issues": []}),
        encoding="utf-8",
    )
    (job_dir / "ragas_scores.json").write_text(
        json.dumps({"metrics": {"groundedness": 0.91, "context_precision": 0.84}}),
        encoding="utf-8",
    )
    (job_dir / "wer_report.json").write_text(
        json.dumps({"wer": 0.032, "wer_percent": 3.2}),
        encoding="utf-8",
    )
    (job_dir / "lufs_report.json").write_text(
        json.dumps({"measurements": {"integrated_lufs": -16.1, "true_peak_dbtp": -1.4}}),
        encoding="utf-8",
    )

    _write_wav(export_dir / "stems" / "speaker_a_001.wav", frames=3200, rate=16000)
    _write_wav(export_dir / "output_mix.wav", frames=8000, rate=16000)
    (export_dir / "study_guide.md").write_text("# Show Notes\n", encoding="utf-8")
    (export_dir / "chapters.json").write_text("[]", encoding="utf-8")

    manifest = manifest_writer.create_manifest(job_dir, export_dir=export_dir)
    manifest_path = export_dir / "export_manifest.json"
    assert manifest_path.is_file()

    # Re-running must not list export_manifest.json inside itself
    manifest = manifest_writer.create_manifest(job_dir, export_dir=export_dir)
    listed_names = {Path(entry["path"]).name for entry in manifest["files"]}
    assert "export_manifest.json" not in listed_names

    types_by_name = {Path(entry["path"]).name: entry["type"] for entry in manifest["files"]}
    assert types_by_name == {
        "speaker_a_001.wav": "stem",
        "output_mix.wav": "mix",
        "study_guide.md": "study_guide",
        "chapters.json": "metadata",
    }
    assert manifest["metadata"]["title"] == "Alexandria Demo"
    assert manifest["metadata"]["total_duration_seconds"] == pytest.approx(0.5)
    assert manifest["qc_metrics"]["passed"] is True
    assert manifest["qc_metrics"]["wer"] == pytest.approx(3.2)

    passed, issues = validate_manifest(manifest_path)
    assert passed is True, f"Unexpected validation issues: {issues}"
    assert issues == []


def test_create_manifest_marks_failed_when_qc_report_missing_or_failed(tmp_path: Path) -> None:
    job_dir = tmp_path / "job_no_qc"
    export_dir = tmp_path / "export_no_qc"
    job_dir.mkdir()
    _write_wav(export_dir / "output_mix.wav")

    manifest = manifest_writer.create_manifest(job_dir, export_dir=export_dir)
    assert manifest["qc_metrics"]["passed"] is False
    assert "qc_report.json not found" in manifest["qc_metrics"]["issues"]

    (job_dir / "qc_report.json").write_text(
        json.dumps({"passed": False, "issues": ["LUFS out of range"]}),
        encoding="utf-8",
    )
    manifest_failed = manifest_writer.create_manifest(job_dir, export_dir=export_dir)
    assert manifest_failed["qc_metrics"]["passed"] is False
    assert manifest_failed["qc_metrics"]["issues"] == ["LUFS out of range"]


def test_create_manifest_rejects_missing_job_dir(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        manifest_writer.create_manifest(tmp_path / "missing_job", export_dir=tmp_path / "export")


def test_manifest_writer_cli_accepts_job_flag(tmp_path: Path) -> None:
    job_dir = tmp_path / "cli_job"
    export_dir = tmp_path / "cli_export"
    job_dir.mkdir()
    _write_wav(export_dir / "stems" / "speaker_a_001.wav")
    _write_wav(export_dir / "output_mix.wav")
    (job_dir / "qc_report.json").write_text(json.dumps({"passed": True, "issues": []}), encoding="utf-8")
    (job_dir / "ragas_scores.json").write_text(
        json.dumps({"metrics": {"groundedness": 0.9, "context_precision": 0.85}}),
        encoding="utf-8",
    )
    (job_dir / "wer_report.json").write_text(json.dumps({"wer_percent": 4.0}), encoding="utf-8")
    (job_dir / "lufs_report.json").write_text(
        json.dumps({"measurements": {"integrated_lufs": -16.0, "true_peak_dbtp": -1.5}}),
        encoding="utf-8",
    )

    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "app" / "packages" / "exporters" / "manifest_writer.py"),
            "--job",
            str(job_dir),
            "--export-dir",
            str(export_dir),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    passed, issues = validate_manifest(export_dir / "export_manifest.json")
    assert passed is True, issues


def test_create_manifest_resolves_dot_and_parent_traversal_job_dirs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    nested_dir = tmp_path / "episode_42" / "nested"
    nested_dir.mkdir(parents=True)
    job_dir = tmp_path / "episode_42"

    monkeypatch.chdir(job_dir)
    manifest_dot = manifest_writer.create_manifest(".")
    assert manifest_dot["job_id"] == "episode_42"
    assert manifest_dot["metadata"]["title"] == "Episode: episode_42"
    assert manifest_dot["metadata"]["description"] == "Podcast deliverables for episode_42"
    assert (job_dir / "dist" / "export" / "episode_42" / "export_manifest.json").is_file()
    assert not (job_dir / "dist" / "export" / "export_manifest.json").exists()

    monkeypatch.chdir(tmp_path)
    manifest_parent = manifest_writer.create_manifest("episode_42/nested/..")
    assert manifest_parent["job_id"] == "episode_42"
    assert (tmp_path / "dist" / "export" / "episode_42" / "export_manifest.json").is_file()
    assert not (tmp_path / "dist" / "export_manifest.json").exists()


def test_create_manifest_rejects_filesystem_root_job_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError, match="job_id"):
        manifest_writer.create_manifest(tmp_path.anchor)

    assert not (tmp_path / "dist" / "export" / "export_manifest.json").exists()
