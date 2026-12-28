"""Unit tests for podcast RSS feed generation."""

from __future__ import annotations

import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from app.packages.exporters.rss_generator import generate_rss

REPO_ROOT = Path(__file__).resolve().parents[2]


def _subprocess_env() -> dict[str, str]:
    env = os.environ.copy()
    env["ALEXANDRIA_GUARD_SKIP"] = "1"
    return env


def test_generate_rss_resolves_current_directory_job_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_dir = tmp_path / "episode_42"
    job_dir.mkdir()
    monkeypatch.chdir(job_dir)

    output = generate_rss(".")

    output_path = Path(output)
    assert output_path == Path("dist/export/episode_42/feed.xml")
    assert output_path.is_file()
    assert not Path("dist/export/feed.xml").exists()

    root = ET.parse(output_path).getroot()
    assert root.findtext("./channel/item/title") == "Episode: episode_42"
    assert root.findtext("./channel/item/guid") == "episode_42"


def test_generate_rss_resolves_parent_traversal_job_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    nested_dir = tmp_path / "episode_42" / "nested"
    nested_dir.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)

    output = generate_rss("episode_42/nested/..")

    output_path = Path(output)
    assert output_path == Path("dist/export/episode_42/feed.xml")
    assert output_path.is_file()
    assert not Path("dist/feed.xml").exists()

    root = ET.parse(output_path).getroot()
    assert root.findtext("./channel/item/title") == "Episode: episode_42"
    assert root.findtext("./channel/item/guid") == "episode_42"


def test_generate_rss_rejects_filesystem_root_job_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError, match="episode name"):
        generate_rss(tmp_path.anchor)

    assert not Path("dist/export/feed.xml").exists()


def test_generate_rss_preserves_standard_job_dir_behavior(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    output = generate_rss("tmp/test_job")

    output_path = Path(output)
    assert output_path == Path("dist/export/test_job/feed.xml")
    assert output_path.is_file()

    root = ET.parse(output_path).getroot()
    assert root.tag == "rss"
    assert root.attrib["version"] == "2.0"
    assert root.findtext("./channel/title") == "Alexandria Podcast"
    assert root.findtext("./channel/item/title") == "Episode: test_job"
    assert root.findtext("./channel/item/guid") == "test_job"
    assert root.findtext("./channel/item/pubDate")


def test_rss_generator_cli_resolves_dot_job_dir(tmp_path: Path) -> None:
    job_dir = tmp_path / "cli_episode"
    job_dir.mkdir()

    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "app" / "packages" / "exporters" / "rss_generator.py"),
            ".",
        ],
        cwd=str(job_dir),
        env=_subprocess_env(),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr
    feed_path = job_dir / "dist" / "export" / "cli_episode" / "feed.xml"
    assert feed_path.is_file()
    assert not (job_dir / "dist" / "export" / "feed.xml").exists()

    root = ET.parse(feed_path).getroot()
    assert root.findtext("./channel/item/title") == "Episode: cli_episode"
    assert root.findtext("./channel/item/guid") == "cli_episode"
