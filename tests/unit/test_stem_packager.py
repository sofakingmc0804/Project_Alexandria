"""Unit tests for per-speaker stem packaging and Clipchamp export naming."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import wave
from pathlib import Path

import pytest

from app.packages.exporters import manifest_writer, stem_packager
from app.packages.tts import synthesizer

REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE2_FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures" / "phase2_test"


def _write_wav(path: Path, payload: bytes = b"\x00\x00" * 400, rate: int = 16000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(payload)


def _subprocess_env() -> dict[str, str]:
    env = os.environ.copy()
    env["ALEXANDRIA_GUARD_SKIP"] = "1"
    return env


def test_package_stems_phase2_fixture_maps_all_host_stems(tmp_path: Path) -> None:
    export_dir = tmp_path / "export_stems"
    manifest = stem_packager.package_stems(PHASE2_FIXTURE_DIR, export_dir=export_dir)

    assert manifest["job_id"] == "phase2_test"
    assert manifest["stem_count"] == 3
    assert manifest["speakers"] == {"a": "Alex", "b": "Jordan"}
    assert [(entry["source_file"], entry["export_file"], entry["speaker_id"], entry["segment_number"]) for entry in manifest["stems"]] == [
        ("host_a_42_2139.wav", "speaker_a_001.wav", "a", 1),
        ("host_a_42_3464.wav", "speaker_a_002.wav", "a", 2),
        ("host_b_43_3442.wav", "speaker_b_001.wav", "b", 1),
    ]

    for entry in manifest["stems"]:
        src = PHASE2_FIXTURE_DIR / "stems" / entry["source_file"]
        dst = export_dir / entry["export_file"]
        assert dst.is_file()
        assert dst.read_bytes() == src.read_bytes()

    written_manifest = json.loads((export_dir / "stem_manifest.json").read_text(encoding="utf-8"))
    assert written_manifest == manifest


def test_package_stems_respects_hosts_yaml_when_second_host_speaks_first(tmp_path: Path) -> None:
    job_dir = tmp_path / "job_reversed"
    stems_dir = job_dir / "stems"
    export_dir = tmp_path / "export"
    job_dir.mkdir(parents=True)

    # Jordan (host_b) speaks first, so Jordan -> speaker_a, Alex (host_a) -> speaker_b
    (job_dir / "script.md").write_text("**Jordan:** First!\n**Alex:** Second!\n", encoding="utf-8")
    _write_wav(stems_dir / "host_a_42_1001.wav", payload=b"\x01\x00" * 100)
    _write_wav(stems_dir / "host_b_43_2002.wav", payload=b"\x02\x00" * 100)

    manifest = stem_packager.package_stems(job_dir, export_dir=export_dir)
    by_source = {entry["source_file"]: entry for entry in manifest["stems"]}
    assert by_source["host_a_42_1001.wav"]["speaker_id"] == "b"
    assert by_source["host_a_42_1001.wav"]["export_file"] == "speaker_b_001.wav"
    assert by_source["host_b_43_2002.wav"]["speaker_id"] == "a"
    assert by_source["host_b_43_2002.wav"]["export_file"] == "speaker_a_001.wav"


def test_package_stems_round_robins_unmatched_stems_without_dropping(tmp_path: Path) -> None:
    job_dir = tmp_path / "job_unmatched"
    stems_dir = job_dir / "stems"
    export_dir = tmp_path / "export"
    job_dir.mkdir(parents=True)

    (job_dir / "script.md").write_text("Host One: Intro\nHost Two: Outro\n", encoding="utf-8")
    for idx in range(5):
        _write_wav(stems_dir / f"clip_{idx:02d}.wav", payload=bytes([idx + 1, 0]) * 50)

    manifest = stem_packager.package_stems(job_dir, export_dir=export_dir)
    assert manifest["stem_count"] == 5
    assert [(e["export_file"], e["speaker_id"], e["segment_number"]) for e in manifest["stems"]] == [
        ("speaker_a_001.wav", "a", 1),
        ("speaker_b_001.wav", "b", 1),
        ("speaker_a_002.wav", "a", 2),
        ("speaker_b_002.wav", "b", 2),
        ("speaker_a_003.wav", "a", 3),
    ]


def test_package_stems_missing_stems_dir_does_not_create_fake_wavs(tmp_path: Path) -> None:
    job_dir = tmp_path / "job_no_stems"
    export_dir = tmp_path / "export"
    job_dir.mkdir(parents=True)

    manifest = stem_packager.package_stems(job_dir, export_dir=export_dir)
    assert manifest["stem_count"] == 0
    assert manifest["stems"] == []
    assert not (job_dir / "stems").exists()
    assert (export_dir / "stem_manifest.json").is_file()


def test_package_stems_rejects_missing_or_file_job_dir(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        stem_packager.package_stems(tmp_path / "missing_job", export_dir=tmp_path / "export")

    file_path = tmp_path / "not_a_dir.txt"
    file_path.write_text("x", encoding="utf-8")
    with pytest.raises(NotADirectoryError):
        stem_packager.package_stems(file_path, export_dir=tmp_path / "export")


def test_package_stems_integrates_with_synthesizer_and_manifest_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ALEXANDRIA_VOICE_CACHE_DIR", str(tmp_path / "voice_cache"))
    job_dir = tmp_path / "synth_job"
    export_root = tmp_path / "dist" / "synth_job"
    stems_export = export_root / "stems"
    job_dir.mkdir(parents=True)

    script_path = job_dir / "script.md"
    script_path.write_text(
        "**Alex:** Opening overview.\n"
        "**Jordan:** Supporting detail.\n"
        "**Alex:** Closing summary.\n",
        encoding="utf-8",
    )
    synthesizer.synthesize_script(script_path, job_dir / "stems")

    stem_manifest = stem_packager.package_stems(job_dir, export_dir=stems_export)
    assert stem_manifest["stem_count"] == 3
    assert [(entry["speaker_id"], entry["segment_number"]) for entry in stem_manifest["stems"]] == [
        ("a", 1),
        ("b", 1),
        ("a", 2),
    ]

    export_manifest = manifest_writer.create_manifest(job_dir, export_dir=export_root)
    stem_entries = [entry for entry in export_manifest["files"] if entry["type"] == "stem"]
    metadata_entries = [entry for entry in export_manifest["files"] if entry["type"] == "metadata"]
    assert len(stem_entries) == 3
    assert all(entry.get("duration_seconds", 0) > 0 for entry in stem_entries)
    assert any(Path(entry["path"]).name == "stem_manifest.json" for entry in metadata_entries)


def test_stem_packager_cli_accepts_job_flag(tmp_path: Path) -> None:
    job_dir = tmp_path / "cli_job"
    export_dir = tmp_path / "cli_export" / "stems"
    job_dir.mkdir(parents=True)
    (job_dir / "script.md").write_text("**Alex:** Hello\n**Jordan:** World\n", encoding="utf-8")
    _write_wav(job_dir / "stems" / "host_a_42_0001.wav")
    _write_wav(job_dir / "stems" / "host_b_43_0002.wav")

    proc = subprocess.run(
        [
            sys.executable,
            "app/packages/exporters/stem_packager.py",
            "--job",
            str(job_dir),
            "--export-dir",
            str(export_dir),
        ],
        cwd=str(REPO_ROOT),
        env=_subprocess_env(),
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert proc.returncode == 0, proc.stderr
    manifest = json.loads((export_dir / "stem_manifest.json").read_text(encoding="utf-8"))
    assert manifest["stem_count"] == 2
    assert (export_dir / "speaker_a_001.wav").is_file()
    assert (export_dir / "speaker_b_001.wav").is_file()


def test_package_stems_resolves_dot_and_parent_traversal_job_dirs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    nested_dir = tmp_path / "episode_42" / "nested"
    nested_dir.mkdir(parents=True)
    job_dir = tmp_path / "episode_42"
    (job_dir / "script.md").write_text("**Alex:** Hi\n", encoding="utf-8")
    _write_wav(job_dir / "stems" / "host_a_001.wav")

    monkeypatch.chdir(job_dir)
    manifest_dot = stem_packager.package_stems(".")
    assert manifest_dot["job_id"] == "episode_42"
    assert (job_dir / "dist" / "export" / "episode_42" / "stems" / "stem_manifest.json").is_file()
    assert (job_dir / "dist" / "export" / "episode_42" / "stems" / "speaker_a_001.wav").is_file()
    assert not (job_dir / "dist" / "export" / "stems" / "stem_manifest.json").exists()

    monkeypatch.chdir(tmp_path)
    manifest_parent = stem_packager.package_stems("episode_42/nested/..")
    assert manifest_parent["job_id"] == "episode_42"
    assert (tmp_path / "dist" / "export" / "episode_42" / "stems" / "stem_manifest.json").is_file()
    assert not (tmp_path / "dist" / "stems" / "stem_manifest.json").exists()


def test_package_stems_rejects_filesystem_root_job_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError, match="job_id"):
        stem_packager.package_stems(tmp_path.anchor)

    assert not (tmp_path / "dist" / "export" / "stems" / "stem_manifest.json").exists()
