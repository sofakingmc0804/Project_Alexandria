"""Behavioral tests for input validation and outputs in audio_exporter.export_audio."""

import json

import pytest

from app.packages.exporters import audio_exporter


def test_export_audio_missing_input_does_not_create_export_dir(tmp_path):
    missing_wav = tmp_path / "does_not_exist.wav"
    export_dir = tmp_path / "nested" / "export"

    with pytest.raises(FileNotFoundError):
        audio_exporter.export_audio(str(missing_wav), str(export_dir))

    assert not export_dir.exists()
    assert not export_dir.parent.exists()


def test_export_audio_directory_input_raises_is_a_directory_without_creating_export_dir(tmp_path):
    input_dir = tmp_path / "stems"
    input_dir.mkdir()
    export_dir = tmp_path / "export"

    with pytest.raises(IsADirectoryError):
        audio_exporter.export_audio(input_dir, export_dir)

    assert not export_dir.exists()


def test_export_audio_valid_input_copies_bytes_and_writes_chapters(tmp_path):
    input_wav = tmp_path / "mix.wav"
    payload = b"RIFF0000WAVEfmt "
    input_wav.write_bytes(payload)
    export_dir = tmp_path / "export"

    audio_exporter.export_audio(input_wav, export_dir)

    assert (export_dir / "output_mix.mp3").read_bytes() == payload
    assert (export_dir / "output_mix.opus").read_bytes() == payload
    chapters_path = export_dir / "chapters.json"
    assert chapters_path.is_file()
    chapters = json.loads(chapters_path.read_text(encoding="utf-8"))
    assert chapters == [
        {"start": 0, "title": "Intro"},
        {"start": 60, "title": "Chapter 1"},
    ]
