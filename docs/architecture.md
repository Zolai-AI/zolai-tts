# Zolai-TTS Architecture

**Status:** IMPLEMENTED SCAFFOLD — framework-first pipeline contract; no trained voice shipped.

## Design Principle

Implement Tedim-specific language logic (normalization, G2P, pronunciation rules) in-repo; delegate speech synthesis to established frameworks. No from-scratch model code.

## High-Level Pipeline

```text
Text (Tedim/Zolai/Zomi)
  -> Frontend normalization (ZVS 2018-safe rules + number stub)
  -> G2P / phonemization (attested digraphs + phonemizer fallback)
  -> Preprocess / schema validation -> text manifest
  -> Provider (Piper real voice | optional Gemini demo)
  -> Audio output (WAV) + evaluation report
```

## Components

| Component | Path | Responsibility | Framework/Library |
|-----------|------|----------------|-------------------|
| Frontend normalization | `src/zolai_tts/frontend/normalize.py` | NFC, whitespace, punctuation, digit boundaries, apostrophe preservation | custom rules; numbers are an explicit no-op stub |
| G2P / phonemization | `src/zolai_tts/frontend/g2p.py`, `phonemize.py` | Provisional grapheme segmentation with ZVS 2018 digraphs; phonemizer fallback | custom rules + `phonemizer` |
| Dataset preparation | `src/zolai_tts/data/` | JSON Schema validation, LJSpeech/Piper text manifests | `jsonschema`, `pyyaml` |
| Provider protocol | `src/zolai_tts/inference/base.py` | `TTSProvider`, frozen `SynthesisResult`, canonical registry (`piper`, `gemini`, `openrouter`) | stdlib |
| Inference CLI | `src/zolai_tts/inference/synthesize.py` | Provider selection, config/model/base-url/format precedence, dry-run planning | `argparse`, `pyyaml` |
| AI SDK layer | `src/zolai_tts/ai_sdk/` | Model/config resolution, redacted config, OpenAI-compatible TTS adapter, capability-gated LiteLLM/PydanticAI adapters | stdlib + optional `openai`/`litellm`/`pydantic-ai-slim` |
| Piper adapter | `src/zolai_tts/providers/piper.py` | Real Zolai voice through a supplied ONNX model | lazy `piper-tts` |
| Gemini adapter | `src/zolai_tts/providers/gemini.py` | Optional Zolai/Zomi demo, v1beta Interactions, consent warning | lazy `google-genai>=2.25.0` |
| OpenRouter adapter | `src/zolai_tts/providers/openrouter.py` | Optional hosted/OpenAI-compatible TTS via `/audio/speech`; env-only key at call time | lazy `openai` |
| Dynamic catalog | `src/zolai_tts/catalog.py` | Live provider/model/voice/format discovery, env keys header-only, curated fallback | stdlib urllib |
| Optional local web studio | `src/zolai_tts/server.py`, `web/` | FastAPI API + React/Vite/shadcn UI; dry-run, live selectors, local runs/recordings | lazy `fastapi`/`uvicorn` (`ui` extra), bun |
| Studio data layer | `src/zolai_tts/db/` (`models.py`, `engine.py`, `repository.py`) | SQLModel tables for providers, models, voices, runs, recordings, contributions, reviews, settings, usage events; SQLite by default, PostgreSQL by URL only | `sqlmodel` (SQLAlchemy 2 + Pydantic) |
| Object storage | `src/zolai_tts/storage.py` | Audio persistence to local disk and/or Cloudflare R2 (S3 API), presigned reads, local mirror so playback works offline | `boto3` (`storage` extra) |
| Session secrets | `src/zolai_tts/secrets.py` | In-memory API keys entered at runtime; allowlisted names, masked status, values never persisted or returned | stdlib |
| Costing and budgets | `src/zolai_tts/costing.py` | Free/paid tier classification, cost estimates from published catalog data or the curated pricing table, budget gate before a paid call | stdlib |
| Management CLI / runtime | `src/zolai_tts/cli.py`, `src/zolai_tts/runtime.py` | Menu/commands for UI lifecycle, doctor/check, gemini/openrouter smoke, passthroughs; PID/log state outside git | stdlib + `rich` |
| Evaluation | `src/zolai_tts/evaluation/` | Duration helper and dependency-free Markdown report | `soundfile`, stdlib |

## Boundary Rules

- Tedim-specific linguistic knowledge lives in `frontend/` and `docs/pronunciation.md`; ZVS 2018 is cited from `zolai-core` by reference, never copied.
- Framework-specific code stays in `providers/` and `configs/`. Internal model/config wiring lives in `ai_sdk/` (lazy optional deps only). Optional local UI code lives in `ui/`; management/runtime code lives in `cli.py`/`runtime.py` and orchestrates existing modules only.
- Large audio/checkpoints stay outside git; versioned schemas live in `dataset/schemas/`.
- Base imports make no network call, read no key and import no optional backend/UI package.
- Runtime UI state/logs live outside git (preferred `/tmp/opencode/zolai-tts-<uid>/`, fallback XDG runtime/cache) and must never contain secrets/API keys.
- `piper` is the real Zolai voice; Gemini/OpenRouter are optional, experimental, and never a substitute for native Tedim/Zolai support.
- Hosted providers have quotas/free-tier/data-use limits; no unlimited-free claims. Do not send community data without informed consent.
- The web studio is a local-only research interface (localhost bind by default); the frontend never sees API key values and all audio/recordings stay in local storage or the configured object store.
- The database is the studio's only persistent state: SQLite (`~/.local/share/zolai-tts/studio.db`) unless `ZOLAI_TTS_DB_URL` points elsewhere. PostgreSQL is a URL plus the `postgres` extra — no code, model, or query changes.
- Schema evolution is additive only: `create_all` builds missing tables and `sync_additive_columns()` issues `ALTER TABLE ADD COLUMN` for model fields an existing table lacks. Nothing is ever dropped, retyped, or rewritten.
- `Run` and `UsageEvent` store `provider_name`/`model` as plain text, not foreign keys, so spending and history survive catalog churn (a provider or model being removed must not erase or orphan cost records). `Voice` and `Model` do reference `Provider`.
- Cost estimates are never invented. A number comes from the provider's published catalog pricing or the curated `MODEL_PRICING` table (each entry carries a source and as-of date); anything unknown stays `None` and the budget gate says so instead of guessing.
- API keys live in the environment or the in-memory session store only — never in the database, an object, a log line, or an API response. Catalog caching is keyed on the credential actually used, so a newly entered key cannot be masked by a cached fetch.
- Contributions require an explicit consent flag (rejected with 403 without it) and store consent, license, and speaker alias alongside the audio.

## External Integrations

- `zolai-core`: ZVS 2018 rules (`zolai/zvs/`, `docs/ZOLAI_SYLLABLE_DESIGN.md`) and normalization references.
- `zolai-datasets`: potential source/target for curated speech metadata.
- Hugging Face / Kaggle: model and dataset hosting for large artifacts.
