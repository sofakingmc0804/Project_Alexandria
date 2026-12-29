"""Unit tests for Phase 7 evaluation and QC modules."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from app.packages.eval import lufs_checker, qc_runner, ragas_scorer


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_ragas_scorer_reads_auditor_schema_when_passing(tmp_path: Path) -> None:
    job_dir = tmp_path / "ragas_pass"
    job_dir.mkdir()
    (job_dir / "script.md").write_text("Alex: Neural networks learn representations.\n", encoding="utf-8")
    (job_dir / "audit_report.json").write_text(
        json.dumps(
            {
                "total_sentences": 4,
                "avg_groundedness": 0.9,
                "grounded_sentences": 4,
                "sentence_audits": [
                    {"sentence_id": 0, "top_relevance": 0.85, "groundedness": 0.9},
                    {"sentence_id": 1, "top_relevance": 0.78, "groundedness": 0.9},
                    {"sentence_id": 2, "top_relevance": 0.91, "groundedness": 0.9},
                    {"sentence_id": 3, "top_relevance": 0.62, "groundedness": 0.9},
                ],
            }
        ),
        encoding="utf-8",
    )

    result = ragas_scorer.calculate_ragas_scores(str(job_dir))

    assert result["passed"] is True
    assert result["metrics"]["groundedness"] == 0.9
    assert result["metrics"]["context_precision"] == 0.95
    assert result["metrics"]["context_recall"] == 0.95
    assert result["issues"] == []
    assert (job_dir / "ragas_scores.json").exists()


def test_ragas_scorer_fails_on_ungrounded_auditor_report(tmp_path: Path) -> None:
    job_dir = tmp_path / "ragas_fail"
    job_dir.mkdir()
    (job_dir / "script.md").write_text("Alex: Unsupported claims here.\n", encoding="utf-8")
    (job_dir / "audit_report.json").write_text(
        json.dumps(
            {
                "total_sentences": 2,
                "avg_groundedness": 0.0,
                "grounded_sentences": 0,
                "sentence_audits": [
                    {"sentence_id": 0, "top_relevance": 0.0, "groundedness": 0.0},
                    {"sentence_id": 1, "top_relevance": 0.2, "groundedness": 0.0},
                ],
            }
        ),
        encoding="utf-8",
    )

    result = ragas_scorer.calculate_ragas_scores(str(job_dir))

    assert result["passed"] is False
    assert result["metrics"]["groundedness"] == 0.0
    assert result["metrics"]["context_precision"] == 0.0
    assert result["metrics"]["context_recall"] == 0.0
    assert len(result["issues"]) == 3


def test_ragas_scorer_preserves_legacy_schema(tmp_path: Path) -> None:
    job_dir = tmp_path / "ragas_legacy"
    job_dir.mkdir()
    (job_dir / "audit_report.json").write_text(
        json.dumps(
            {
                "groundedness_score": 0.85,
                "retrievals": [{"score": 0.8}, {"score": 0.9}, {"score": 0.2}],
                "total_sentences": 10,
                "verified_sentences": 8,
            }
        ),
        encoding="utf-8",
    )

    result = ragas_scorer.calculate_ragas_scores(str(job_dir))

    assert result["metrics"]["groundedness"] == 0.85
    assert result["metrics"]["context_precision"] == 0.667
    assert result["metrics"]["context_recall"] == 0.8
    assert result["passed"] is False


def test_lufs_checker_is_deterministic_across_python_hash_seeds(tmp_path: Path) -> None:
    job_dir = tmp_path / "lufs_det"
    job_dir.mkdir()
    (job_dir / "output_mix.wav").write_bytes(b"RIFFdemo")

    script_path = str(REPO_ROOT / "app" / "packages" / "eval" / "lufs_checker.py")
    reports = []
    for seed in ("11111", "99999"):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        proc = subprocess.run(
            [sys.executable, script_path, str(job_dir)],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        reports.append(json.loads((job_dir / "lufs_report.json").read_text(encoding="utf-8")))

    assert reports[0]["measurements"] == reports[1]["measurements"]
    assert reports[0]["compliance"] == reports[1]["compliance"]


def test_lufs_checker_finds_mix_wav_and_reports_compliance_failures(tmp_path: Path) -> None:
    job_dir = tmp_path / "lufs_mix"
    job_dir.mkdir()
    (job_dir / "mix.wav").write_bytes(b"RIFFmix")

    with patch.object(
        lufs_checker,
        "mock_lufs_measurement",
        return_value={"integrated_lufs": -13.5, "loudness_range": 8.0, "true_peak_dbtp": -0.4},
    ):
        result = lufs_checker.check_lufs_compliance(str(job_dir))

    assert result["audio_file"] == "mix.wav"
    assert result["passed"] is False
    assert result["compliance"] == {"lufs": False, "true_peak": False}
    assert len(result["issues"]) == 2


def test_qc_runner_detects_continuity_checker_blockers_and_passed_false(tmp_path: Path) -> None:
    job_dir = tmp_path / "continuity_fail"
    job_dir.mkdir()
    (job_dir / "continuity_report.json").write_text(
        json.dumps(
            {
                "job_id": "continuity_fail",
                "passed": False,
                "blockers": ["No script found"],
                "warnings": ["Script seems very short"],
                "issues": [],
            }
        ),
        encoding="utf-8",
    )

    continuity = qc_runner.load_continuity_report(job_dir)
    assert continuity == {"blockers": 1, "warnings": 1, "passed": False}


def test_qc_runner_ignores_stale_report_when_eval_script_exits_nonzero(tmp_path: Path) -> None:
    job_dir = tmp_path / "stale_report"
    job_dir.mkdir()
    (job_dir / "wer_report.json").write_text(json.dumps({"passed": True, "wer_percent": 2.0}), encoding="utf-8")

    failed_proc = subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="boom")
    with patch("app.packages.eval.qc_runner.subprocess.run", return_value=failed_proc):
        result = qc_runner.run_wer_check(job_dir)

    assert result["passed"] is False
    assert "boom" in result["error"]


def test_qc_runner_reports_accurate_wer_error_and_runs_from_other_cwd(tmp_path: Path, monkeypatch) -> None:
    job_dir = tmp_path / "qc_missing_script"
    job_dir.mkdir()
    (job_dir / "outline.yaml").write_text("title: Demo\n", encoding="utf-8")
    (job_dir / "continuity_report.json").write_text(
        json.dumps({"passed": False, "blockers": ["No script found"], "warnings": [], "issues": []}),
        encoding="utf-8",
    )

    monkeypatch.chdir(tmp_path)
    report = qc_runner.run_qc(str(job_dir))

    assert report["passed"] is False
    assert report["checks"]["continuity"]["passed"] is False
    assert report["checks"]["wer"]["passed"] is False
    assert report["checks"]["deliverables"]["passed"] is False
    assert "WER 0% exceeds threshold" not in report["issues"]
    assert any("wer_report.json not produced" in issue for issue in report["issues"])
    assert "1 continuity blockers found" in report["issues"]
    assert "Missing files: script.md" in report["issues"]
    assert (job_dir / "qc_report.json").exists()


def test_qc_runner_passes_complete_valid_job(tmp_path: Path) -> None:
    job_dir = tmp_path / "qc_pass_job"
    job_dir.mkdir()
    (job_dir / "script.md").write_text(
        "## Chapter 1\n\n**Alex:** Neural networks learn layered representations from data.\n"
        "**Jordan:** That capability powers modern speech and language systems today.\n",
        encoding="utf-8",
    )
    (job_dir / "outline.yaml").write_text("title: Demo Episode\n", encoding="utf-8")
    (job_dir / "output_mix.wav").write_bytes(b"RIFFpass")
    (job_dir / "continuity_report.json").write_text(
        json.dumps({"passed": True, "blockers": [], "warnings": [], "issues": []}),
        encoding="utf-8",
    )
    (job_dir / "audit_report.json").write_text(
        json.dumps(
            {
                "total_sentences": 2,
                "avg_groundedness": 0.9,
                "grounded_sentences": 2,
                "sentence_audits": [
                    {"sentence_id": 0, "top_relevance": 0.85, "groundedness": 0.9},
                    {"sentence_id": 1, "top_relevance": 0.82, "groundedness": 0.9},
                ],
            }
        ),
        encoding="utf-8",
    )

    with patch.object(
        qc_runner,
        "run_lufs_check",
        return_value={"passed": True, "issues": []},
    ):
        report = qc_runner.run_qc(str(job_dir))

    assert report["passed"] is True
    assert report["checks"] == {
        "ragas": {"passed": True},
        "wer": {"passed": True},
        "lufs": {"passed": True},
        "continuity": {"passed": True},
        "deliverables": {"passed": True},
    }
    assert report["issues"] == []
    saved = json.loads((job_dir / "qc_report.json").read_text(encoding="utf-8"))
    assert saved == report


def test_lufs_checker_finds_export_mix_from_cwd_dist_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = tmp_path / "workspace"
    job_dir = workspace / "deep" / "nested" / "ep_42"
    job_dir.mkdir(parents=True)
    export_dir = workspace / "dist" / "export" / "ep_42"
    export_dir.mkdir(parents=True)
    exported_mix = export_dir / "output_mix.mp3"
    exported_mix.write_bytes(b"ID3demo")

    monkeypatch.chdir(workspace)
    found = lufs_checker.find_mix_file(Path("deep/nested/ep_42"))
    assert found == exported_mix.resolve()

    with patch.object(
        lufs_checker,
        "mock_lufs_measurement",
        return_value={"integrated_lufs": -16.0, "loudness_range": 7.5, "true_peak_dbtp": -1.2},
    ):
        result = lufs_checker.check_lufs_compliance("deep/nested/ep_42")

    assert result["job_id"] == "ep_42"
    assert result["audio_file"] == "output_mix.mp3"
    assert result["passed"] is True
    assert not (job_dir / "output_mix.wav").exists()


def test_eval_modules_resolve_dot_and_parent_traversal_job_ids(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_dir = tmp_path / "episode_99"
    nested = job_dir / "nested"
    nested.mkdir(parents=True)
    (job_dir / "script.md").write_text(
        "## Chapter 1\n\n**Alex:** Neural networks learn layered representations from data.\n"
        "**Jordan:** That capability powers modern speech and language systems today.\n",
        encoding="utf-8",
    )
    (job_dir / "outline.yaml").write_text("title: Episode 99\n", encoding="utf-8")
    (job_dir / "output_mix.wav").write_bytes(b"RIFFep99")
    (job_dir / "continuity_report.json").write_text(
        json.dumps({"passed": True, "blockers": [], "warnings": [], "issues": []}),
        encoding="utf-8",
    )
    (job_dir / "audit_report.json").write_text(
        json.dumps(
            {
                "total_sentences": 2,
                "avg_groundedness": 0.9,
                "grounded_sentences": 2,
                "sentence_audits": [
                    {"sentence_id": 0, "top_relevance": 0.85, "groundedness": 0.9},
                    {"sentence_id": 1, "top_relevance": 0.82, "groundedness": 0.9},
                ],
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.chdir(job_dir)
    ragas_result = ragas_scorer.calculate_ragas_scores(".")
    assert ragas_result["job_id"] == "episode_99"

    with patch.object(
        lufs_checker,
        "mock_lufs_measurement",
        return_value={"integrated_lufs": -16.0, "loudness_range": 7.0, "true_peak_dbtp": -1.2},
    ):
        lufs_result = lufs_checker.check_lufs_compliance(".")
    assert lufs_result["job_id"] == "episode_99"

    monkeypatch.chdir(tmp_path)
    with patch.object(
        qc_runner,
        "run_lufs_check",
        return_value={"passed": True, "issues": []},
    ):
        qc_report = qc_runner.run_qc("episode_99/nested/..")
    assert qc_report["job_id"] == "episode_99"
    assert qc_report["passed"] is True
    assert json.loads((job_dir / "ragas_scores.json").read_text(encoding="utf-8"))["job_id"] == "episode_99"
    assert json.loads((job_dir / "wer_report.json").read_text(encoding="utf-8"))["job_id"] == "episode_99"
    assert json.loads((job_dir / "qc_report.json").read_text(encoding="utf-8"))["job_id"] == "episode_99"


def test_eval_modules_reject_non_directory_and_root_job_paths(tmp_path: Path) -> None:
    file_path = tmp_path / "not_a_dir.txt"
    file_path.write_text("demo", encoding="utf-8")
    root_path = Path(tmp_path.anchor)

    for fn in (
        ragas_scorer.calculate_ragas_scores,
        lufs_checker.check_lufs_compliance,
        qc_runner.run_qc,
    ):
        with pytest.raises(NotADirectoryError):
            fn(str(file_path))
        with pytest.raises(ValueError, match="Cannot derive job_id"):
            fn(str(root_path))


def test_qc_runner_preserves_error_details_for_ragas_and_lufs_failures(tmp_path: Path) -> None:
    job_dir = tmp_path / "qc_error_details"
    job_dir.mkdir()
    (job_dir / "script.md").write_text("**Alex:** Hello world today.\n", encoding="utf-8")
    (job_dir / "outline.yaml").write_text("title: Demo\n", encoding="utf-8")

    with (
        patch.object(qc_runner, "run_ragas_check", return_value={"passed": False, "error": "ragas crashed"}),
        patch.object(qc_runner, "run_wer_check", return_value={"passed": True}),
        patch.object(qc_runner, "run_lufs_check", return_value={"passed": False, "error": "lufs crashed"}),
    ):
        report = qc_runner.run_qc(str(job_dir))

    assert report["passed"] is False
    assert "RAGAS check failed: ragas crashed" in report["issues"]
    assert "LUFS check failed: lufs crashed" in report["issues"]
