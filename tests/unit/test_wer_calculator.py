"""Unit tests for WER calculator (Phase 7 evaluation)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.packages.eval import wer_calculator


# Catches greedy speaker-tag regex spanning from bold emphasis to the next speaker tag and deleting spoken dialogue.
def test_normalize_text_preserves_bold_emphasis_before_next_speaker_tag() -> None:
    script = (
        "## Chapter 1\n\n"
        "**Alex:** Today we cover **neural networks** and deep learning.\n\n"
        "**Jordan:** Next we explore **transformers** in detail.\n"
    )

    words = wer_calculator.normalize_text(script)

    assert words == [
        "today",
        "we",
        "cover",
        "neural",
        "networks",
        "and",
        "deep",
        "learning",
        "next",
        "we",
        "explore",
        "transformers",
        "in",
        "detail",
    ]


# Catches evaluate_wer undercounting reference words and writing a skewed report when script.md uses bold emphasis.
def test_evaluate_wer_counts_all_words_when_script_has_bold_emphasis(tmp_path: Path) -> None:
    job_dir = tmp_path / "bold_job"
    job_dir.mkdir()
    script = (
        "## Chapter 1\n\n"
        "**Alex:** Today we cover **neural networks** and deep learning concepts.\n\n"
        "**Jordan:** Next we explore **transformers** and attention mechanisms.\n"
    )
    (job_dir / "script.md").write_text(script, encoding="utf-8")

    result = wer_calculator.evaluate_wer(str(job_dir))
    report_path = job_dir / "wer_report.json"

    assert report_path.exists()
    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved == result
    assert result["job_id"] == "bold_job"
    assert result["reference_words"] == 16
    assert result["passed"] is True


# Verifies inline speaker tags, punctuation removal, apostrophe retention, and lowercase normalization.
def test_normalize_text_strips_headers_and_speaker_tags_keeping_contractions() -> None:
    script = "## Intro\n**Host A:** Don't skip **Host B:** We're ready!"

    assert wer_calculator.normalize_text(script) == [
        "don't",
        "skip",
        "we're",
        "ready",
    ]


# Verifies calculate_wer computes edit distance ratio and handles empty inputs safely.
def test_calculate_wer_basic_and_empty_cases() -> None:
    assert wer_calculator.calculate_wer([], []) == 0.0
    assert wer_calculator.calculate_wer([], ["extra"]) == 1.0
    assert wer_calculator.calculate_wer(["hello", "world"], ["hello", "world"]) == 0.0
    assert wer_calculator.calculate_wer(["one", "two", "three", "four"], ["one", "too", "three", "four"]) == 0.25


# Verifies evaluate_wer fails cleanly when script.md is missing.
def test_evaluate_wer_missing_script_returns_failure(tmp_path: Path) -> None:
    job_dir = tmp_path / "empty_job"
    job_dir.mkdir()

    result = wer_calculator.evaluate_wer(str(job_dir))

    assert result == {"passed": False, "wer": 1.0}


# Verifies CLI invocation produces wer_report.json with full word count for a script containing bold emphasis.
def test_cli_invocation_writes_report_preserving_bold_dialogue(tmp_path: Path) -> None:
    job_dir = tmp_path / "cli_bold_job"
    job_dir.mkdir()
    (job_dir / "script.md").write_text(
        "## Chapter 1\n\n"
        "**Alex:** Learn about **gradient descent** and optimization.\n\n"
        "**Jordan:** That helps models converge.\n",
        encoding="utf-8",
    )

    repo_root = Path(__file__).resolve().parents[2]
    proc = subprocess.run(
        [sys.executable, str(repo_root / "app" / "packages" / "eval" / "wer_calculator.py"), str(job_dir)],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr
    saved = json.loads((job_dir / "wer_report.json").read_text(encoding="utf-8"))
    assert saved["job_id"] == "cli_bold_job"
    assert saved["reference_words"] == 10
    assert saved["passed"] is True


def test_evaluate_wer_resolves_relative_and_parent_traversal_job_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_dir = tmp_path / "rel_job"
    (job_dir / "nested").mkdir(parents=True)
    (job_dir / "script.md").write_text(
        "**Alex:** Clear audio verification checks relative job directories.\n",
        encoding="utf-8",
    )

    monkeypatch.chdir(job_dir)
    dot_result = wer_calculator.evaluate_wer(".")
    assert dot_result["job_id"] == "rel_job"

    monkeypatch.chdir(tmp_path)
    parent_result = wer_calculator.evaluate_wer("rel_job/nested/..")
    assert parent_result["job_id"] == "rel_job"


def test_evaluate_wer_rejects_non_directory_and_root_paths(tmp_path: Path) -> None:
    file_path = tmp_path / "file.txt"
    file_path.write_text("demo", encoding="utf-8")

    with pytest.raises(NotADirectoryError):
        wer_calculator.evaluate_wer(str(file_path))

    with pytest.raises(ValueError, match="Cannot derive job_id"):
        wer_calculator.evaluate_wer(str(Path(tmp_path.anchor)))
