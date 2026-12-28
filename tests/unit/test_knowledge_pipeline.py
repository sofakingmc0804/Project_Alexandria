"""Unit tests for Phase K knowledge curator, scorer, and pack builder."""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

import yaml

from app.packages.knowledge import curator, normalizer, pack_builder, scorer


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


def _read_catalog(catalog_path: Path) -> list[dict[str, str]]:
    with open(catalog_path, "r", newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _write_catalog(catalog_path: Path, rows: list[dict[str, str]]) -> None:
    catalog_path.parent.mkdir(parents=True, exist_ok=True)
    with open(catalog_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CATALOG_FIELDNAMES)
        writer.writeheader()
        for row in rows:
            full_row = {field: "" for field in CATALOG_FIELDNAMES}
            full_row.update(row)
            writer.writerow(full_row)


def test_curate_file_creates_catalog_and_is_idempotent(tmp_path: Path, monkeypatch) -> None:
    """Curating copies file with SHA256 prefix, creates catalog parent dirs, and skips duplicates."""
    catalog_path = tmp_path / "catalog" / "source_catalog.csv"
    raw_dir = tmp_path / "sources_raw"
    src = tmp_path / "input" / "notes.md"
    src.parent.mkdir(parents=True)
    src.write_text("# Notes\n\nSome educational content.", encoding="utf-8")

    monkeypatch.setattr(curator, "CATALOG_PATH", catalog_path)
    monkeypatch.setattr(curator, "SOURCES_RAW_PATH", raw_dir)

    assert curator.curate_file(src, "science") is True
    assert curator.curate_file(src, "science") is True

    rows = _read_catalog(catalog_path)
    assert len(rows) == 1
    assert rows[0]["topic"] == "science"
    assert rows[0]["status"] == "raw"
    assert rows[0]["is_duplicate"] == "false"
    assert Path(rows[0]["file_path"]).exists()
    assert Path(rows[0]["file_path"]).name.endswith("_notes.md")


def test_curate_file_rejects_missing_or_directory(tmp_path: Path, monkeypatch) -> None:
    """Non-existent paths and directories fail cleanly without creating catalog entries."""
    catalog_path = tmp_path / "catalog" / "source_catalog.csv"
    monkeypatch.setattr(curator, "CATALOG_PATH", catalog_path)
    monkeypatch.setattr(curator, "SOURCES_RAW_PATH", tmp_path / "sources_raw")

    assert curator.curate_file(tmp_path / "missing.txt", "history") is False
    assert curator.curate_file(tmp_path, "history") is False
    assert not catalog_path.exists()


def test_score_all_handles_empty_and_missing_catalog(tmp_path: Path, monkeypatch) -> None:
    """Empty catalogs succeed without IndexError and missing catalogs return 1."""
    missing = tmp_path / "missing.csv"
    monkeypatch.setattr(scorer, "CATALOG_PATH", missing)
    monkeypatch.setattr(scorer, "SOURCES_CLEAN_PATH", tmp_path / "sources_clean")
    assert scorer.score_all() == 1

    empty_catalog = tmp_path / "catalog" / "source_catalog.csv"
    _write_catalog(empty_catalog, [])
    monkeypatch.setattr(scorer, "CATALOG_PATH", empty_catalog)
    assert scorer.score_all() == 0
    assert _read_catalog(empty_catalog) == []


def test_end_to_end_curate_normalize_score_and_build_pack(tmp_path: Path, monkeypatch) -> None:
    """Curate, normalize, score, and pack-build produce sorted non-duplicate YAML packs."""
    catalog_path = tmp_path / "catalog" / "source_catalog.csv"
    raw_dir = tmp_path / "sources_raw"
    clean_dir = tmp_path / "sources_clean"
    packs_dir = tmp_path / "packs"
    inputs_dir = tmp_path / "inputs"
    inputs_dir.mkdir(parents=True)

    short_doc = inputs_dir / "short.txt"
    short_doc.write_text("Brief note.", encoding="utf-8")

    rich_doc = inputs_dir / "rich.txt"
    rich_doc.write_text(
        "\n\n".join(f"Paragraph {i}: " + ("detail " * 80) for i in range(12)),
        encoding="utf-8",
    )

    dup_doc = inputs_dir / "dup.txt"
    dup_doc.write_text("Duplicate content that should be excluded.", encoding="utf-8")

    monkeypatch.setattr(curator, "CATALOG_PATH", catalog_path)
    monkeypatch.setattr(curator, "SOURCES_RAW_PATH", raw_dir)
    monkeypatch.setattr(curator, "detect_language_from_file", lambda _p: "en")
    monkeypatch.setattr(normalizer, "CATALOG_PATH", catalog_path)
    monkeypatch.setattr(normalizer, "SOURCES_CLEAN_PATH", clean_dir)
    monkeypatch.setattr(scorer, "CATALOG_PATH", catalog_path)
    monkeypatch.setattr(scorer, "SOURCES_CLEAN_PATH", clean_dir)
    monkeypatch.setattr(pack_builder, "CATALOG_PATH", catalog_path)
    monkeypatch.setattr(pack_builder, "SOURCES_CLEAN_PATH", clean_dir)
    monkeypatch.setattr(pack_builder, "PACKS_PATH", packs_dir)

    assert curator.curate_file(short_doc, "physics") is True
    assert curator.curate_file(rich_doc, "physics") is True
    assert curator.curate_file(dup_doc, "physics") is True

    # Mark dup_doc as duplicate before building pack
    rows = _read_catalog(catalog_path)
    for row in rows:
        if row["file_path"].endswith("_dup.txt"):
            row["is_duplicate"] = "true"
    _write_catalog(catalog_path, rows)

    assert normalizer.normalize_all() == 0
    assert scorer.score_all() == 0

    scored_rows = _read_catalog(catalog_path)
    scores_by_name = {
        Path(r["file_path"]).name.split("_", 1)[1]: int(r["quality_score"])
        for r in scored_rows
    }
    assert scores_by_name["rich.txt"] > scores_by_name["short.txt"]

    assert pack_builder.build_pack("physics", "en") == 0
    pack_path = packs_dir / "physics_en.yaml"
    assert pack_path.exists()

    pack_data = yaml.safe_load(pack_path.read_text(encoding="utf-8"))
    assert pack_data["name"] == "physics_en_pack"
    assert pack_data["topic"] == "physics"
    assert pack_data["language"] == "en"
    assert pack_data["total_sources"] == 2
    datetime.fromisoformat(pack_data["created"])
    # Highest quality score must come first
    assert pack_data["sources"][0]["file_path"].endswith("_rich.txt")
    assert pack_data["sources"][1]["file_path"].endswith("_short.txt")


def test_pack_builder_enforces_size_limit_and_missing_cases(tmp_path: Path, monkeypatch) -> None:
    """Pack builder enforces MAX_SIZE_MB and returns 1 for missing catalog or no matches."""
    monkeypatch.setattr(pack_builder, "CATALOG_PATH", tmp_path / "missing.csv")
    monkeypatch.setattr(pack_builder, "PACKS_PATH", tmp_path / "packs")
    assert pack_builder.build_pack("physics", "en") == 1

    catalog_path = tmp_path / "catalog" / "source_catalog.csv"
    _write_catalog(
        catalog_path,
        [
            {
                "file_path": "knowledge/sources_raw/huge.txt",
                "sha256": "1111",
                "file_size_bytes": str(200 * 1024 * 1024),
                "language": "en",
                "topic": "physics",
                "quality_score": "95",
                "is_duplicate": "false",
                "status": "cleaned",
            },
            {
                "file_path": "knowledge/sources_raw/small.txt",
                "sha256": "2222",
                "file_size_bytes": "1024",
                "language": "en",
                "topic": "physics",
                "quality_score": "75.0",
                "is_duplicate": "",
                "status": "cleaned",
            },
        ],
    )
    monkeypatch.setattr(pack_builder, "CATALOG_PATH", catalog_path)

    assert pack_builder.build_pack("physics", "es") == 1
    assert pack_builder.build_pack("physics", "en") == 0

    pack_data = yaml.safe_load((tmp_path / "packs" / "physics_en.yaml").read_text(encoding="utf-8"))
    assert pack_data["total_sources"] == 1
    assert pack_data["sources"][0]["sha256"] == "2222"
    assert pack_data["sources"][0]["quality_score"] == 75
