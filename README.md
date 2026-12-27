# Project Alexandria

An offline-first, multilingual knowledge-to-audio research pipeline and validation harness. It defines YAML/JSON configuration schemas, persona templates, ontology rules, retrieval and RAG audit modules, audio mastering settings, and deterministic quality gates (`manifest.schema.json`, `output_menu.schema.json`, `validate_manifest.py`).

## 60-Second Quickstart

```bash
git clone https://github.com/sofakingmc0804/Project_Alexandria.git
cd Project_Alexandria
python -m pip install -r requirements.txt
python examples/run_validation_demo.py
```

The validation demo runs three checks locally without external API keys:

1. `scripts/validate_config.py`: verifies all 5 YAML configs (`hosts`, `mastering`, `retrieval`, `output_menu`, `personas/conversational_educator`).
2. `tests/test_pipeline_smoke.py`: verifies fixture audio, transcript JSON, schemas, and validators.
3. `scripts/validate/validate_manifest.py`: validates `examples/golden_output/manifest.json` against quality thresholds.

## Repository Layout

| Path | Purpose |
|---|---|
| `app/` | Ingestion, knowledge scoring, planning, RAG audit, continuity, CLI, and worker packages |
| `configs/` | Editable YAML configs and JSON schemas (`output_menu.yaml`, `retrieval.yaml`, `mastering.yaml`, `hosts.yaml`, `personas/`) |
| `schemas/` | Project-wide data contracts and `source_catalog.schema.json` |
| `examples/` | Runnable offline validation demo and `golden_output/` reference manifest + study guide |
| `scripts/` | Config validator (`validate_config.py`) and manifest validator (`validate/validate_manifest.py`) |
| `docs/` | Engineering specs (`PRD.md`, `SPEC.md`, `SYSTEM_ANALYSIS.md`, `Knowledge_Source_Organization.md`) |
| `tests/` | Smoke test, fixtures, unit tests, and integration tests |

## Customize Configuration

Edit YAML files under `configs/` rather than hardcoding pipeline options:

- `configs/output_menu.yaml`: select deliverables (stems, mixes, study guides), length mode, and mix profile.
- `configs/personas/`: add or adjust speaker voice config and tone traits.
- `configs/retrieval.yaml`: configure embedding model, chunking, and retrieval quality thresholds.
- `configs/mastering.yaml`: set target loudness (`LUFS`), crossfade duration, and export formats.

## Run Checks Locally

```bash
ruff check --select E4,E7,E9,F app scripts tests examples
python scripts/validate_config.py
python tests/test_pipeline_smoke.py
python -m pytest tests/ -q
```
