# Project Setup — zolai-tts

## Stack
- Python, TTS research scripts (VibeVoice/Gemini experiments)

## Setup
- Create Python env; install repo dependencies.
- Set `GEMINI_API_KEY` via env var only when running live Gemini tests.

## Development
- Use scripts under `scripts/` and docs in `docs/`.

## Validation
- `python -m pytest` for offline tests; live tests opt-in.

## Notes
- Read `zolai-tts/AGENTS.md` before editing.
- Keep secrets in env vars/secret stores; never commit `.env`.
- Use Conventional Commits and verify changes before handoff.
