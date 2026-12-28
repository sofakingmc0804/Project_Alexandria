"""Manifest Writer - Creates schema-compliant export manifest listing deliverables."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Any
import wave

import yaml


REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG_PATH = REPO_ROOT / "configs" / "output_menu.yaml"

DEFAULT_OUTPUT_CONFIG: dict[str, Any] = {
    "deliverables": ["stems", "upload_mix"],
    "length_mode": "full",
    "persona": "conversational_educator",
    "mix_profile": "clean",
}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _wav_duration_seconds(path: Path) -> float | None:
    if path.suffix.lower() != ".wav":
        return None
    try:
        with wave.open(str(path), "rb") as wf:
            rate = wf.getframerate()
            if rate <= 0:
                return None
            return round(wf.getnframes() / rate, 3)
    except (wave.Error, EOFError, OSError):
        return None


def _classify_file_type(rel_path: Path) -> str:
    parts_lower = {part.lower() for part in rel_path.parts[:-1]}
    name_lower = rel_path.name.lower()
    stem_lower = rel_path.stem.lower()

    if (
        "stems" in parts_lower or name_lower.startswith("speaker_") or "stem" in stem_lower
    ) and name_lower != "stem_manifest.json":
        return "stem"
    if "mixes" in parts_lower or "mix" in stem_lower:
        return "mix"
    if ("promos" in parts_lower or name_lower.startswith("promo_")) and name_lower != "promo_manifest.json":
        return "promo"
    if rel_path.suffix.lower() == ".md" or "study_guide" in stem_lower or "notes" in stem_lower:
        return "study_guide"
    if "transcript" in stem_lower:
        return "transcript"
    return "metadata"


def _load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, yaml.YAMLError):
        return {}


def _load_output_config(config_path: Path | None) -> dict[str, Any]:
    if config_path is not None and not config_path.is_file():
        raise FileNotFoundError(f"Output menu config not found: {config_path}")
    target_path = config_path if config_path is not None else DEFAULT_CONFIG_PATH
    loaded = _load_yaml(target_path)
    return {
        "deliverables": list(loaded.get("deliverables") or DEFAULT_OUTPUT_CONFIG["deliverables"]),
        "length_mode": str(loaded.get("length_mode") or DEFAULT_OUTPUT_CONFIG["length_mode"]),
        "persona": str(loaded.get("persona") or DEFAULT_OUTPUT_CONFIG["persona"]),
        "mix_profile": str(loaded.get("mix_profile") or DEFAULT_OUTPUT_CONFIG["mix_profile"]),
    }


def _collect_files(export_path: Path) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for file_path in sorted(export_path.rglob("*")):
        if not file_path.is_file():
            continue
        if file_path.name == "export_manifest.json" and file_path.parent == export_path:
            continue
        rel_path = file_path.relative_to(export_path)
        entry: dict[str, Any] = {
            "path": file_path.as_posix(),
            "type": _classify_file_type(rel_path),
            "size_bytes": file_path.stat().st_size,
            "checksum_sha256": _sha256_file(file_path),
        }
        duration = _wav_duration_seconds(file_path)
        if duration is not None:
            entry["duration_seconds"] = duration
        entries.append(entry)
    return entries


def _build_qc_metrics(job_path: Path) -> dict[str, Any]:
    qc_report = _load_json(job_path / "qc_report.json")
    ragas_report = _load_json(job_path / "ragas_scores.json")
    wer_report = _load_json(job_path / "wer_report.json")
    lufs_report = _load_json(job_path / "lufs_report.json")

    has_qc_report = bool(qc_report)
    issues = qc_report.get("issues")
    if not isinstance(issues, list):
        issues = []
    if not has_qc_report and not issues:
        issues = ["qc_report.json not found"]

    qc_metrics: dict[str, Any] = {
        "passed": bool(qc_report.get("passed", False)) if has_qc_report else False,
        "issues": [str(item) for item in issues],
    }

    ragas_metrics = ragas_report.get("metrics") if isinstance(ragas_report.get("metrics"), dict) else {}
    if isinstance(ragas_metrics.get("groundedness"), (int, float)):
        qc_metrics["groundedness"] = float(ragas_metrics["groundedness"])
    if isinstance(ragas_metrics.get("context_precision"), (int, float)):
        qc_metrics["context_precision"] = float(ragas_metrics["context_precision"])

    if isinstance(wer_report.get("wer_percent"), (int, float)):
        qc_metrics["wer"] = float(wer_report["wer_percent"])
    elif isinstance(wer_report.get("wer"), (int, float)):
        raw_wer = float(wer_report["wer"])
        qc_metrics["wer"] = raw_wer * 100.0 if raw_wer <= 1.0 else raw_wer

    lufs_measurements = (
        lufs_report.get("measurements") if isinstance(lufs_report.get("measurements"), dict) else {}
    )
    if isinstance(lufs_measurements.get("integrated_lufs"), (int, float)):
        qc_metrics["lufs"] = float(lufs_measurements["integrated_lufs"])
    if isinstance(lufs_measurements.get("true_peak_dbtp"), (int, float)):
        qc_metrics["true_peak_db"] = float(lufs_measurements["true_peak_dbtp"])

    return qc_metrics


def create_manifest(
    job_dir: str | Path,
    export_dir: str | Path | None = None,
    config_path: str | Path | None = None,
) -> dict[str, Any]:
    """Build and write export_manifest.json matching configs/manifest.schema.json."""
    job_path = Path(job_dir).resolve()
    if not job_path.exists():
        raise FileNotFoundError(f"Job directory not found: {job_path}")
    if not job_path.is_dir():
        raise NotADirectoryError(f"Job path is not a directory: {job_path}")
    job_id = job_path.name
    if not job_id:
        raise ValueError(f"Cannot derive job_id from job_dir: {job_dir!r}")

    export_path = Path(export_dir) if export_dir is not None else Path("dist/export") / job_id
    export_path.mkdir(parents=True, exist_ok=True)

    config = _load_output_config(Path(config_path) if config_path is not None else None)
    files = _collect_files(export_path)
    qc_metrics = _build_qc_metrics(job_path)

    outline = _load_yaml(job_path / "outline.yaml")
    job_manifest = _load_json(job_path / "manifest.json")

    mix_durations = [
        entry["duration_seconds"]
        for entry in files
        if entry["type"] == "mix" and isinstance(entry.get("duration_seconds"), (int, float))
    ]
    if mix_durations:
        total_duration_seconds = float(max(mix_durations))
    else:
        validation = outline.get("validation") if isinstance(outline.get("validation"), dict) else {}
        outline_minutes = validation.get("total_duration")
        total_duration_seconds = (
            round(float(outline_minutes) * 60.0, 3) if isinstance(outline_minutes, (int, float)) else 0.0
        )

    metadata = {
        "title": str(outline.get("title") or job_manifest.get("title") or f"Episode: {job_id}"),
        "description": str(
            outline.get("description")
            or job_manifest.get("description")
            or f"Podcast deliverables for {job_id}"
        ),
        "language": str(job_manifest.get("language") or outline.get("language") or "en"),
        "persona": config["persona"],
        "mix_profile": config["mix_profile"],
        "total_duration_seconds": total_duration_seconds,
    }

    manifest: dict[str, Any] = {
        "job_id": job_id,
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "files": files,
        "metadata": metadata,
        "qc_metrics": qc_metrics,
        "config": config,
    }

    output_path = export_path / "export_manifest.json"
    output_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Manifest created: {output_path}")
    return manifest


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create export_manifest.json for a job")
    parser.add_argument("positional_job", nargs="?", help="Job directory path")
    parser.add_argument("--job", dest="job_flag", help="Job directory path")
    parser.add_argument("--export-dir", dest="export_dir", help="Optional export directory path")
    parser.add_argument("--config", dest="config_path", help="Optional output_menu.yaml path")
    return parser.parse_args(argv)


if __name__ == "__main__":
    args = _parse_args(sys.argv[1:])
    target_job = args.job_flag or args.positional_job or "tmp/test_job"
    try:
        create_manifest(target_job, export_dir=args.export_dir, config_path=args.config_path)
    except (FileNotFoundError, NotADirectoryError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
