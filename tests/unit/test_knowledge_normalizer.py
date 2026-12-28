"""Unit tests for knowledge source normalizer (Phase K)."""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from app.packages.knowledge import normalizer


CATALOG_FIELDNAMES = [
    "file_path",
    "sha256",
    "file_size_bytes",
    "language",
    "topic",
    "quality_score",
    "is_duplicate",
    "duplicate_of",
    "date_added",
    "last_processed",
    "status",
    "processing_notes",
]


def _write_catalog(catalog_path: Path, rows: list[dict[str, str]]) -> None:
    catalog_path.parent.mkdir(parents=True, exist_ok=True)
    with open(catalog_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CATALOG_FIELDNAMES)
        writer.writeheader()
        for row in rows:
            full_row = {field: "" for field in CATALOG_FIELDNAMES}
            full_row.update(row)
            writer.writerow(full_row)


def _read_catalog(catalog_path: Path) -> list[dict[str, str]]:
    with open(catalog_path, "r", newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_normalize_all_updates_catalog_status_and_skips_cleaned_on_rerun(
    tmp_path: Path, monkeypatch
) -> None:
    """Successfully normalized rows become 'cleaned' and are not re-normalized on rerun."""
    raw_dir = tmp_path / "sources_raw"
    clean_dir = tmp_path / "sources_clean"
    catalog_path = tmp_path / "catalog" / "source_catalog.csv"
    raw_dir.mkdir(parents=True)

    raw_txt = raw_dir / "abcd1234_intro.txt"
    raw_txt.write_text("First version of intro notes.", encoding="utf-8")

    raw_md = raw_dir / "ef567890_guide.md"
    raw_md.write_text("# Guide\n\nNormalized markdown body.", encoding="utf-8")

    already_clean_raw = raw_dir / "11223344_existing.txt"
    already_clean_raw.write_text("Should not be reprocessed.", encoding="utf-8")
    existing_timestamp = "2026-01-01T00:00:00"

    _write_catalog(
        catalog_path,
        [
            {
                "file_path": str(raw_txt),
                "sha256": "abcd1234",
                "file_size_bytes": str(raw_txt.stat().st_size),
                "language": "en",
                "topic": "science",
                "is_duplicate": "false",
                "status": "raw",
            },
            {
                "file_path": str(raw_md),
                "sha256": "ef567890",
                "file_size_bytes": str(raw_md.stat().st_size),
                "language": "en",
                "topic": "science",
                "is_duplicate": "false",
                "status": "raw",
            },
            {
                "file_path": str(already_clean_raw),
                "sha256": "11223344",
                "file_size_bytes": str(already_clean_raw.stat().st_size),
                "language": "en",
                "topic": "science",
                "is_duplicate": "false",
                "last_processed": existing_timestamp,
                "status": "cleaned",
            },
        ],
    )

    monkeypatch.setattr(normalizer, "CATALOG_PATH", catalog_path)
    monkeypatch.setattr(normalizer, "SOURCES_CLEAN_PATH", clean_dir)

    assert normalizer.normalize_all() == 0

    clean_txt = clean_dir / "abcd1234_intro.txt"
    clean_md = clean_dir / "ef567890_guide.txt"
    assert clean_txt.read_text(encoding="utf-8") == "First version of intro notes."
    assert clean_md.read_text(encoding="utf-8") == "# Guide\n\nNormalized markdown body."
    assert not (clean_dir / "11223344_existing.txt").exists()

    rows = _read_catalog(catalog_path)
    assert [row["status"] for row in rows] == ["cleaned", "cleaned", "cleaned"]
    assert rows[0]["last_processed"]
    assert rows[1]["last_processed"]
    datetime.fromisoformat(rows[0]["last_processed"])
    datetime.fromisoformat(rows[1]["last_processed"])
    assert rows[2]["last_processed"] == existing_timestamp

    # Mutate raw source and re-run normalize_all(): already-cleaned rows must be skipped.
    first_processed = rows[0]["last_processed"]
    raw_txt.write_text("Second version that should not overwrite cleaned file.", encoding="utf-8")

    assert normalizer.normalize_all() == 0
    assert clean_txt.read_text(encoding="utf-8") == "First version of intro notes."
    rerun_rows = _read_catalog(catalog_path)
    assert rerun_rows[0]["last_processed"] == first_processed


def test_normalize_all_keeps_failed_rows_raw(tmp_path: Path, monkeypatch) -> None:
    """Rows that fail normalization stay 'raw' while succeeded rows become 'cleaned'."""
    raw_dir = tmp_path / "sources_raw"
    clean_dir = tmp_path / "sources_clean"
    catalog_path = tmp_path / "catalog" / "source_catalog.csv"
    raw_dir.mkdir(parents=True)

    valid_file = raw_dir / "aaaa1111_valid.txt"
    valid_file.write_text("Valid content.", encoding="utf-8")

    missing_file = raw_dir / "bbbb2222_missing.txt"
    empty_file = raw_dir / "cccc3333_empty.txt"
    empty_file.write_text("   \n\t  ", encoding="utf-8")

    _write_catalog(
        catalog_path,
        [
            {"file_path": str(valid_file), "sha256": "aaaa1111", "status": "raw"},
            {"file_path": str(missing_file), "sha256": "bbbb2222", "status": "raw"},
            {"file_path": str(empty_file), "sha256": "cccc3333", "status": "raw"},
        ],
    )

    monkeypatch.setattr(normalizer, "CATALOG_PATH", catalog_path)
    monkeypatch.setattr(normalizer, "SOURCES_CLEAN_PATH", clean_dir)

    assert normalizer.normalize_all() == 0

    rows = _read_catalog(catalog_path)
    assert rows[0]["status"] == "cleaned"
    assert rows[0]["last_processed"]
    assert rows[1]["status"] == "raw"
    assert rows[1]["last_processed"] == ""
    assert rows[2]["status"] == "raw"
    assert rows[2]["last_processed"] == ""


def test_normalize_all_handles_empty_catalog(tmp_path: Path, monkeypatch) -> None:
    """Header-only catalog succeeds cleanly without error."""
    catalog_path = tmp_path / "catalog" / "source_catalog.csv"
    clean_dir = tmp_path / "sources_clean"
    _write_catalog(catalog_path, [])

    monkeypatch.setattr(normalizer, "CATALOG_PATH", catalog_path)
    monkeypatch.setattr(normalizer, "SOURCES_CLEAN_PATH", clean_dir)

    assert normalizer.normalize_all() == 0
    assert _read_catalog(catalog_path) == []


def test_normalize_all_missing_catalog_returns_error(tmp_path: Path, monkeypatch) -> None:
    """Missing catalog file returns exit code 1."""
    monkeypatch.setattr(normalizer, "CATALOG_PATH", tmp_path / "missing.csv")
    monkeypatch.setattr(normalizer, "SOURCES_CLEAN_PATH", tmp_path / "sources_clean")

    assert normalizer.normalize_all() == 1
