"""
Stem Packager - Copies per-speaker stems to export folder with Clipchamp naming
Provides stems in format: speaker_a_001.wav, speaker_b_001.wav, etc.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_HOSTS_CONFIG = REPO_ROOT / "configs" / "hosts.yaml"

_PLAIN_SPEAKER_RE = re.compile(r"^([A-Za-z][A-Za-z0-9 _-]{0,31}):(?!//)\s*")


def load_script(job_dir: Path) -> str:
    """Load script to understand speaker assignments."""
    script_path = job_dir / "script.md"
    if not script_path.exists():
        return ""
    return script_path.read_text(encoding="utf-8")


def extract_speakers_from_script(script: str) -> list[str]:
    """
    Extract unique speakers from script in order of appearance.
    Supports markdown bold speaker tags (**Alex:** or **Alex**:) and plain
    ``Speaker: text`` lines.
    """
    bold_speakers: list[str] = []
    plain_speakers: list[str] = []

    for raw_line in script.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("**") and ":" in line:
            parts = line.split("**")
            if len(parts) >= 3:
                speaker = parts[1].split(":", 1)[0].strip()
                if speaker and speaker not in bold_speakers:
                    bold_speakers.append(speaker)
                continue
        match = _PLAIN_SPEAKER_RE.match(line)
        if match:
            speaker = match.group(1).strip()
            if speaker and speaker not in plain_speakers:
                plain_speakers.append(speaker)

    speakers = bold_speakers or plain_speakers
    return speakers if speakers else ["Speaker A", "Speaker B"]


def _load_host_id_by_name(config_path: Path | None) -> dict[str, str]:
    """Return mapping of lowercase host display name -> lowercase host id."""
    target = config_path if config_path is not None else DEFAULT_HOSTS_CONFIG
    if not target.is_file():
        return {}
    try:
        raw = yaml.safe_load(target.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    if not isinstance(raw, dict):
        return {}
    mapping: dict[str, str] = {}
    for entry in raw.get("hosts", []) or []:
        if not isinstance(entry, dict):
            continue
        host_id = str(entry.get("id", "")).strip().lower()
        name = str(entry.get("name", "")).strip().lower()
        if host_id and name:
            mapping[name] = host_id
    return mapping


def _contains_token(stem_name_lower: str, token: str) -> bool:
    if not token:
        return False
    pattern = rf"(?:^|_){re.escape(token)}(?:_|$)"
    return re.search(pattern, stem_name_lower) is not None


def _match_speaker_id(
    stem_name_lower: str,
    speaker_map: dict[str, str],
    host_id_by_name: dict[str, str],
) -> str | None:
    # 1. Token-boundary match for explicit speaker name or configured host id
    ordered_speakers = sorted(speaker_map.items(), key=lambda item: len(item[0]), reverse=True)
    for speaker, letter in ordered_speakers:
        speaker_slug = speaker.lower().replace(" ", "_")
        if _contains_token(stem_name_lower, speaker_slug):
            return letter
        host_id = host_id_by_name.get(speaker.lower())
        if host_id and _contains_token(stem_name_lower, host_id):
            return letter

    # 2. Substring fallback for explicit speaker name (e.g., alex001.wav)
    for speaker, letter in ordered_speakers:
        speaker_slug = speaker.lower().replace(" ", "_")
        if speaker_slug and speaker_slug in stem_name_lower:
            return letter

    # 3. Generic speaker_<letter> / host_<letter> tokens
    for letter in speaker_map.values():
        if _contains_token(stem_name_lower, f"speaker_{letter}") or _contains_token(
            stem_name_lower, f"host_{letter}"
        ):
            return letter

    return None


def package_stems(
    job_dir: str | Path,
    export_dir: str | Path | None = None,
    config_path: str | Path | None = None,
) -> dict[str, Any]:
    """
    Package stems from job directory to export location
    with Clipchamp-compatible naming.
    """
    job_path = Path(job_dir).resolve()
    if not job_path.exists():
        raise FileNotFoundError(f"Job directory not found: {job_path}")
    if not job_path.is_dir():
        raise NotADirectoryError(f"Job path is not a directory: {job_path}")
    job_id = job_path.name
    if not job_id:
        raise ValueError(f"Cannot derive job_id from job_dir: {job_dir!r}")

    if export_dir is not None:
        export_path = Path(export_dir)
    else:
        export_path = Path("dist/export") / job_id / "stems"

    export_path.mkdir(parents=True, exist_ok=True)

    script = load_script(job_path)
    speakers = extract_speakers_from_script(script)

    speaker_map: dict[str, str] = {}
    for i, speaker in enumerate(speakers):
        letter = chr(97 + i) if i < 26 else f"s{i + 1}"
        speaker_map[speaker] = letter

    print(f"Identified {len(speakers)} speakers: {', '.join(speakers)}")

    stems_dir = job_path / "stems"
    stem_files = sorted(stems_dir.glob("*.wav")) if stems_dir.is_dir() else []
    if not stems_dir.is_dir():
        print(f"Warning: Stems directory not found at {stems_dir}")
    elif not stem_files:
        print("Warning: No WAV stem files found")

    host_id_by_name = _load_host_id_by_name(Path(config_path) if config_path is not None else None)
    letters = list(speaker_map.values())
    per_speaker_counts: dict[str, int] = {}
    manifest_entries: list[dict[str, Any]] = []
    unmatched_idx = 0

    for stem_file in stem_files:
        stem_name_lower = stem_file.stem.lower()
        speaker_id = _match_speaker_id(stem_name_lower, speaker_map, host_id_by_name)

        if speaker_id is None:
            speaker_id = letters[unmatched_idx % len(letters)]
            unmatched_idx += 1

        per_speaker_counts[speaker_id] = per_speaker_counts.get(speaker_id, 0) + 1
        segment_num = per_speaker_counts[speaker_id]
        output_name = f"speaker_{speaker_id}_{segment_num:03d}.wav"
        output_path = export_path / output_name

        shutil.copy2(stem_file, output_path)
        print(f"Copied {stem_file.name} -> {output_name}")

        manifest_entries.append(
            {
                "source_file": stem_file.name,
                "export_file": output_name,
                "speaker_id": speaker_id,
                "segment_number": segment_num,
            }
        )

    manifest: dict[str, Any] = {
        "job_id": job_id,
        "export_directory": str(export_path),
        "stem_count": len(manifest_entries),
        "speakers": {letter: sp for sp, letter in speaker_map.items()},
        "stems": manifest_entries,
    }

    manifest_path = export_path / "stem_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    print(f"\nPackaged {len(manifest_entries)} stems to {export_path}")
    print(f"Manifest: {manifest_path}")
    print("\nStem files ready for Clipchamp import!")
    return manifest


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Package per-speaker WAV stems for export")
    parser.add_argument("positional_job", nargs="?", help="Job directory path")
    parser.add_argument("positional_export_dir", nargs="?", help="Optional export directory path")
    parser.add_argument("--job", dest="job_flag", help="Job directory path")
    parser.add_argument("--export-dir", dest="export_dir", help="Optional export directory path")
    parser.add_argument("--config", dest="config_path", help="Optional hosts.yaml path")
    return parser.parse_args(argv)


if __name__ == "__main__":
    args = _parse_args(sys.argv[1:])
    target_job = args.job_flag or args.positional_job
    if not target_job:
        print("Usage: python stem_packager.py <job_dir> [export_dir]", file=sys.stderr)
        print("Example: python stem_packager.py tmp/test_job dist/export/test_job/stems", file=sys.stderr)
        sys.exit(1)

    target_export = args.export_dir or args.positional_export_dir
    try:
        package_stems(target_job, target_export, config_path=args.config_path)
    except (FileNotFoundError, NotADirectoryError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)

