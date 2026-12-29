"""Tests for persona configuration discovery and loading."""

from __future__ import annotations

import json
from pathlib import Path

from app.packages.writer import scripter
from app.packages.writer.persona_loader import PersonaCard, load_persona_cards


def test_load_persona_cards_handles_null_lexical_preferences(tmp_path: Path) -> None:
    persona_file = tmp_path / "narrator.yaml"
    persona_file.write_text(
        "name: Calm Narrator\n"
        "voice_config:\n"
        "lexical_preferences:\n"
        "tone_traits:\n"
        "style_notes: Keep pacing steady.\n",
        encoding="utf-8",
    )

    cards = load_persona_cards(tmp_path)

    assert cards == {
        "narrator": PersonaCard(
            id="narrator",
            display_name="Calm Narrator",
            voice_id=None,
            fallback_voice_id=None,
            lexical_favor=(),
            lexical_avoid=(),
            tone_traits=(),
            style_notes="Keep pacing steady.",
        )
    }


def test_load_persona_cards_preserves_populated_lexical_preferences(tmp_path: Path) -> None:
    persona_file = tmp_path / "editor.yaml"
    persona_file.write_text(
        "name: Sharp Editor\n"
        "voice_config:\n"
        "  primary_voice_id: v_primary\n"
        "  fallback_voice_id: v_fallback\n"
        "lexical_preferences:\n"
        "  encouraged_words:\n"
        "    - concise\n"
        "  avoid_phrases:\n"
        "    - very long\n"
        "tone_traits:\n"
        "  - direct\n"
        "style_notes: Trim filler.\n",
        encoding="utf-8",
    )

    cards = load_persona_cards(tmp_path)

    assert cards == {
        "editor": PersonaCard(
            id="editor",
            display_name="Sharp Editor",
            voice_id="v_primary",
            fallback_voice_id="v_fallback",
            lexical_favor=("concise",),
            lexical_avoid=("very long",),
            tone_traits=("direct",),
            style_notes="Trim filler.",
        )
    }


def test_scripter_generate_script_with_null_lexical_preferences_persona(
    tmp_path: Path, monkeypatch
) -> None:
    persona_dir = tmp_path / "personas"
    persona_dir.mkdir()
    (persona_dir / "calm_narrator.yaml").write_text(
        "id: calm_narrator\n"
        "name: Calm Narrator\n"
        "voice_config:\n"
        "lexical_preferences:\n"
        "  # encouraged_words:\n"
        "  # avoid_phrases:\n"
        "tone_traits:\n"
        "  - calm\n",
        encoding="utf-8",
    )

    job_dir = tmp_path / "job"
    job_dir.mkdir()
    selection = {
        "selection": [
            {
                "title": "Opening",
                "segments": [{"text": "Steady pacing keeps listeners engaged."}],
            }
        ]
    }
    (job_dir / "selection.json").write_text(json.dumps(selection), encoding="utf-8")

    monkeypatch.setattr(scripter, "load_hosts", lambda: {"hosts": [{"name": "Alex"}]})
    monkeypatch.setattr(scripter, "load_output_menu", lambda: {"persona": "calm_narrator"})
    monkeypatch.setattr(
        scripter, "load_persona_cards", lambda: load_persona_cards(persona_dir)
    )

    result = scripter.generate_script(job_dir)
    script_text = (job_dir / "script.md").read_text(encoding="utf-8")

    assert result["job_id"] == job_dir.name
    assert "**Alex:** Steady pacing keeps listeners engaged." in script_text
