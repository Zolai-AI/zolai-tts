# Zolai-TTS
![License: TBD](https://img.shields.io/badge/License-TBD-lightgrey.svg)
![Version: 0.1.0](https://img.shields.io/badge/Version-0.1.0-blue.svg)

Open-source research and development of Text-to-Speech (TTS) technology for **Tedim Zolai**, focusing on pronunciation, speech datasets, low-resource language synthesis, and accessible voice technology.

> Status: **IMPLEMENTED SCAFFOLD / EXPERIMENTAL** — offline tooling and CLI contracts are implemented; no trained community voice or production model is shipped yet.

## Goals

- Build a reproducible Tedim/Zolai TTS research pipeline.
- Create and document speech dataset guidelines for low-resource language collection.
- Use established TTS frameworks/libraries where possible instead of building synthesis from scratch.
- Support accessible voice technology for the Zomi/Tedim community.

## Repository Boundaries

| Repo | Responsibility |
|------|----------------|
| `zolai-core` | Shared language resources and linguistic infrastructure |
| `zolai-tts` | Speech synthesis, audio datasets, and voice models |
| Future `zolai-asr` | Automatic speech recognition, if needed |

## Framework-First Approach

| Area | Primary library/framework | Role |
|------|---------------------------|------|
| TTS training | [Piper](https://github.com/rhasspy/piper) (VITS-based) | Lightweight, deployable ONNX voices; real Tedim/Zolai voice path |
| TTS experimentation | Coqui TTS / VITS | Research experiments in a **separate environment** (pins `pandas<2.0`) |
| Low-resource bootstrapping | [Meta MMS-TTS](https://huggingface.co/facebook/mms-tts) | Local `transformers`+`torch` VITS adapter (`providers/mms.py`), default `facebook/mms-tts-ctd` (Tedim); env via `zolai-tts setup mms` |
| Optional hosted demos | Gemini TTS (`gemini-3.8-flash-tts`) / OpenRouter TTS (OpenAI-compatible) | Zolai/Zomi demo requests only; **experimental**, no native support |
| Audio processing | librosa, soundfile, pydub | Resampling, trimming, feature extraction |
| Text normalization | num2words + custom Tedim rules | Numbers, abbreviations, punctuation, orthography normalization |
| G2P / phonemization | phonemizer + rule-based fallback | Provisional grapheme segmentation; ZVS 2018 digraph inventory |
| Dataset format/validation | pandas, jsonschema | Metadata validation, dataset packaging |
| Evaluation | UTMOS / MCD / MOS | Objective and human evaluation (report templates implemented) |

Framework choices remain **PROPOSED** until validated against dataset size, licensing and deployment targets.

## Project Structure

```text
zolai-tts/
├── pyproject.toml              # Package, dependency groups, console scripts, tooling
├── configs/
│   ├── example.yaml            # Safe-loaded example config (no keys/models)
│   └── README.md
├── dataset/
│   ├── schemas/                # Versioned JSON Schemas (utterance, metadata)
│   └── metadata/sample.jsonl   # 3 placeholder records; no audio committed
├── docs/                       # Architecture, framework choice, dataset, pronunciation
├── src/zolai_tts/
│   ├── frontend/               # normalize.py, g2p.py, phonemize.py
│   ├── data/                   # preprocess.py, validate.py, formats.py
│   ├── inference/              # base.py (protocol/registry), synthesize.py (CLI)
│   ├── providers/              # piper.py (real voice), gemini.py/openrouter.py (optional)
│   ├── catalog.py              # dynamic, env-aware provider/model/voice catalog
│   ├── server.py               # optional FastAPI web API (lazy optional imports)
│   └── evaluation/             # objective.py, report.py
├── web/                        # React + Vite + Tailwind + shadcn/ui frontend
├── tests/                      # Offline pytest suite + opt-in live marker
└── research/                   # Baselines and paper notes
```

## Quick Start

```bash
# Recommended: set up everything (env + python deps + web + piper + db)
uv run zolai-tts setup all

# Or set up components individually:
uv run zolai-tts setup env      # .env from .env.example
uv run zolai-tts setup python   # uv sync --extra dev --extra ui
uv run zolai-tts setup web      # bun install + bun run build
uv run zolai-tts setup piper    # Python 3.12 venv + piper-tts (local ONNX)
uv run zolai-tts setup mms      # Python 3.12 venv + torch/transformers (~1 GB, opt-in)
uv run zolai-tts setup db       # init + migrate + compatibility check

uv run zolai-tts --help
uv run zolai-tts doctor
uv run --extra dev python -m pytest            # offline; live Gemini test skipped
uv run --extra dev python -m ruff check src tests
uv run --extra dev python -m mypy src
uv run zolai-tts-prepare --help
uv run zolai-tts-synth --help

mkdir -p /tmp/opencode/zolai-tts/out
uv run zolai-tts prepare -- --input dataset/metadata/sample.jsonl \
  --schema dataset/schemas/utterance.schema.json \
  --out-dir /tmp/opencode/zolai-tts/out --format piper
uv run zolai-tts synth -- --text "Pasian in leitung a piangsak hi." \
  --provider piper --voice /replace/with/real/zolai-voice.onnx \
  --language zolai --out /tmp/opencode/zolai-tts/out/synth.wav --dry-run

# OpenRouter dry-run (no key/network; requires voice/model supported by endpoint)
uv run zolai-tts synth -- --text "Hello" --provider openrouter --voice alloy \
  --model openai/gpt-4o-mini-tts --response-format mp3 --language en \
  --out /tmp/opencode/zolai-tts/out/or.mp3 --dry-run
```

`--dry-run` writes no audio and needs no key or backend. Real synthesis requires a
real ONNX voice supplied via `--voice`; none is committed.

## Zolai pronunciation bridge (English voices)

No Zolai voice model exists yet, so any English Piper ONNX voice can stand in for
community demos. The problem is that espeak-ng's English G2P reads Tedim orthography
with English sound values (`khua` → /k.hu.a/, `thang` → /θæŋ/). The bridge in
`src/zolai_tts/frontend/bridge.py` converts Zolai text to explicit IPA *before*
handing it to Piper, using Piper's `[[raw phonemes]]` block syntax, which bypasses
espeak's English reader while keeping its punctuation and number handling:

| Grapheme | IPA | | Grapheme | IPA |
|---|---|---|---|---|
| `kh th ph gh bh ch` | `kʰ tʰ pʰ ɡʰ bʰ tʃʰ` | | `ng` | `ŋ` |
| `hl` | `ɬ` | | `aw ai au ei oi` | `aʊ aɪ aʊ eɪ ɔɪ` |
| long vowels `aa ee oo` | `aː eː oː` | | pawfi `'` | `ʔ` |
| `in it i` (pronouns) | `ʔin ʔit ʔi` | | final `o` | `oʊ` |

- **Piper**: enabled automatically for Zolai language codes on `en-*` voices; the
  output respects each voice's phoneme inventory (missing symbols fall back to the
  nearest supported one). Flag: `--bridge auto|on|off`, `--tone off|stress`.
- **Hosted (Gemini/OpenRouter)**: `--bridge respell` rewrites the text with
  English-style respelling (`kh → k`, `kei → kay`, `in → in'`, final `o → oh`) so
  English TTS models approximate Zolai pronunciation from the spelling alone.
- **Studio**: exposed as the *Zolai bridge* selector (and a tone toggle for Piper)
  in the Synthesize card; the run metadata records the bridged text.

Honest limits: English voices cannot reproduce lexical **tone** (high/mid/low) —
the `stress` approximation is crude; vowel length and `ʔ` onsets are approximations
that will vary by voice. Real fidelity still comes from training a Zolai voice on
community recordings (`dataset/schemas/`). The bridge is the stopgap that makes
today's English voices speak the language legibly.

```bash
# Works with any installed English voice — the bridge is automatic for Zolai text:
# "Jesus wept." — attested verse, JHN 11:35 (data/zolai.db bible_verses, zo_tedim2010)
uv run --extra ui zolai-tts synth -- --provider piper --language ted \
  --voice en_US-lessac-medium --text "Tua ciangin Jesuh zong a kap hi." --out /tmp/zolai-bridge.wav

# Force the bridge off (raw espeak English reading) for comparison:
uv run --extra ui zolai-tts synth -- --provider piper --language ted --bridge off \
  --voice en_US-lessac-medium --text "Amaute khempeuh in ne-in a kham uh hi." --out /tmp/zolai-raw.wav
```

Both examples are verbatim from the Bible corpus (learned, not invented):
`Tua ciangin Jesuh zong a kap hi.` = "Jesus wept." (JHN 11:35);
`Amaute khempeuh in ne-in a kham uh hi.` = "And they did all eat, and were
filled." (MRK 6:42) — source `data/zolai.db` → `bible_verses.zo_tedim2010`.

The result JSON reports `bridged_text`, the per-word mapping, any phonemes the
voice lacked, and the tone mode, so every synthesis is auditable.

## Menu CLI & Local UI Management

```bash
uv run zolai-tts --help
uv run zolai-tts menu
uv run zolai-tts doctor

# API server (FastAPI on :7860; serves web/dist when built)
uv run zolai-tts ui start --host 127.0.0.1 --port 7860
uv run zolai-tts ui status
uv run zolai-tts ui logs --lines 40
uv run zolai-tts ui open            # prints URL; add --launch to use xdg-open
uv run zolai-tts ui stop
uv run zolai-tts ui restart

# Web studio (React/Vite dev server on :5174, proxies /api to :7860)
uv run zolai-tts web start
uv run zolai-tts web status
uv run zolai-tts web logs --lines 40
uv run zolai-tts web stop
uv run zolai-tts web build           # bun run build -> web/dist (single-port app via API)

uv run zolai-tts check              # ruff + mypy + pytest
uv run zolai-tts gemini-smoke       # env key presence only; --live is opt-in
uv run zolai-tts openrouter-smoke   # env key presence only; --live is opt-in (uses quota/credits)
```

Quick shell shortcuts (same CLI, no duplicated logic):

```bash
./menu.sh status     # API + Web JSON status
./menu.sh up         # API + Vite dev (:7860 + :5174)
./menu.sh up --build # build web/dist first, API only
./menu.sh down       # stop both servers
./menu.sh open       # print/launch the live app URL
```

- The CLI orchestrates existing modules; it does not duplicate synthesis logic.
- Server lifecycle state/logs are stored outside git in `/tmp/opencode/zolai-tts-<uid>/` (fallback: XDG runtime/cache dir) as `ui.state.json`/`web.state.json`. State files contain PID/host/port/cmd metadata only — **no API keys or secrets**.
- `doctor` and `gemini-smoke` report env key presence only; they never print or persist secret values. `gemini-smoke --live` is opt-in and uses quota.
- `ui start` runs `python -m zolai_tts.server` in background; `web start` runs the Vite dev server from `web/` with `bun` (falls back to `npm`). Status validates the recorded PID against `/proc` cmdline (`zolai_tts.server` / `vite`) and stops the whole process group, so child processes die with the recorded pid; stale state is cleaned automatically.

## Optional Local Web UI (FastAPI + React)

```bash
# Backend (Python API + static frontend build)
uv sync --extra dev --extra ui
bun install --cwd web                    # JS deps (bun is the project package manager)
bun run --cwd web build                  # outputs web/dist (served by FastAPI)
uv run --extra ui zolai-tts-ui --help
uv run --extra ui zolai-tts-ui           # foreground, localhost:7860 by default

# Frontend dev server (optional; proxies /api to the FastAPI server)
bun run --cwd web dev                    # http://127.0.0.1:5174
# …or let the CLI manage it: uv run zolai-tts web start|stop|status|logs|build

# Optional extras for the studio's own layers
uv sync --extra storage                  # boto3, for Cloudflare R2 object storage
uv sync --extra postgres                 # psycopg, for a PostgreSQL studio database
```

### Studio data layer

Runs, recordings, contributions, reviews, settings and usage events are stored in
**SQLModel** tables (SQLAlchemy 2 + Pydantic), not JSON files.

```bash
uv run zolai-tts db status                # dialect, file/URL, row counts
uv run zolai-tts db reclassify-tiers      # re-derive free/paid tiers from live slugs + pricing
uv run zolai-tts db storage               # local + R2 backend info (masked)
uv run zolai-tts db storage-copy          # copy existing local audio into R2
uv run zolai-tts db migrate               # import pre-SQLite JSON state, once
```

- Default database: SQLite at `~/.local/share/zolai-tts/studio.db` (WAL, foreign
  keys on). Point at PostgreSQL with `ZOLAI_TTS_DB_URL=postgresql://…` plus the
  `postgres` extra — no code change, and no password is ever echoed in status output.
- Migrations are additive: new model fields become `ALTER TABLE ADD COLUMN` on the
  next start. Nothing is dropped or rewritten, so a studio database is safe to keep.
- `Run` and `UsageEvent` keep provider/model as text rather than a foreign key, so
  cost history survives a provider or model disappearing from a live catalog.

### Object storage (local disk and Cloudflare R2)

Audio is written to local storage by default. Set the R2 credentials in the
environment and pick the backend in **Settings → Storage** (or
`POST /api/settings`) to route new objects to R2 through the S3 API:

```bash
export ZOLAI_TTS_R2_ACCOUNT_ID=…      # account id or full endpoint
export ZOLAI_TTS_R2_BUCKET=…
export ZOLAI_TTS_R2_ACCESS_KEY_ID=…
export ZOLAI_TTS_R2_SECRET_ACCESS_KEY=…
export ZOLAI_TTS_STORAGE_BACKEND=auto  # local | r2 | auto
```

When R2 is active each object is still mirrored locally, so playback keeps working
offline; the API resolves a read from the local copy or a presigned R2 URL.
Selecting R2 without complete credentials is refused with an explicit error rather
than silently falling back.

### Session keys, tiers and budgets

- **Settings → API keys** holds provider keys in memory for the running process.
  Names are allowlisted, values are never returned, logged, stored, or sent to the
  browser; the API reports presence, source and a masked hint only.
- **Settings → Tiers** sets a free/paid preference per provider. The catalog then
  lists only matching models unless a request overrides it explicitly.
- **Cost** shows spend by provider, model and tier plus daily/monthly budgets.
  Estimates come only from published catalog pricing or a curated table with a
  source and as-of date — an unknown price stays unknown, and a paid call that
  cannot be priced is blocked in free-only mode instead of guessed.

- The UI is a local research surface, not a hosted production service. `--share`
  binds `0.0.0.0` explicitly; the default is localhost only.
- FastAPI and uvicorn are optional (`ui` extra) and imported lazily; base installs
  and imports do not require them. Gradio is no longer used.
- The React frontend uses Vite, Tailwind CSS v4 and shadcn/ui components. Provider,
  model, voice and format selectors are populated from the live catalog endpoints.
- Catalog fetches resolve keys at request time (header only), and the catalog cache
  is keyed on the credential used, so a key you just entered is the one that is sent.
- **Dry run** builds a redacted request plan with no key/network. Real synthesis
  requires a voice and, for hosted providers, an API key.
- Voice contributions are recorded in the browser or uploaded, and are rejected
  without an explicit consent tick; consent, license and speaker alias are stored
  with the audio. **Sound check** reviews are stored against the run, so the same
  clip can be re-checked after a model or voice change.
- Piper needs a local ONNX voice. `piper-tts` is incompatible with Python >=3.13,
  so use the dedicated setup: `zolai-tts setup piper` (creates `.venv-piper312`
  with Python 3.12 and installs `piper-tts`). Put `.onnx`/`.onnx.json` voices in
  `voices/piper/` or pass an absolute `--voice` path.
  Gemini/OpenRouter remain experimental for Tedim/Zolai/Zomi.
- **MMS** (Meta Massively Multilingual Speech) runs locally through
  `transformers` + `torch`. That stack is heavy and lives in its own
  environment: `zolai-tts setup mms` creates `.venv-mms312` (Python 3.12) and
  installs the CPU-only torch build — set `ZOLAI_TTS_MMS_CUDA=1` for a GPU
  build. The provider synthesizes through that interpreter by subprocess, so
  the studio venv stays lean. Default model `facebook/mms-tts-ctd` (Tedim);
  weights download to the Hugging Face cache on first use.
  `zolai-tts doctor` reports readiness.

## Optional Hosted Providers / AI SDK Layer

### Gemini (optional)

```bash
# Set ZOLAI_TTS_GEMINI_API_KEY in your shell; never commit its value.
uv run --extra gemini zolai-tts-synth --text "Pasian" \
  --provider gemini --voice Kore --language zolai --model gemini-3.8-flash-tts \
  --out /tmp/opencode/zolai-tts/out/gemini.wav
```

### OpenRouter (optional, OpenAI-compatible)

```bash
# Set ZOLAI_TTS_OPENROUTER_API_KEY in your shell; never commit its value.
uv sync --extra openrouter
uv run --extra openrouter zolai-tts-synth --text "Hello" \
  --provider openrouter --voice alloy --model openai/gpt-4o-mini-tts \
  --response-format mp3 --language en \
  --out /tmp/opencode/zolai-tts/out/openrouter.mp3
```

Previously used free OpenRouter model IDs (availability/quotas/data-use terms can change; **not unlimited-free**):
- `fish-audio/s2.1-pro-free:free` (Fish Audio S2.1 Pro Free)
- `heygen/heygen-voice-1-turbo:free` (HeyGen Voice Turbo)

### Optional AI SDK adapters

```bash
uv sync --extra openrouter      # OpenAI SDK / OpenAI-compatible endpoints
uv sync --extra ai-litellm      # LiteLLM adapter (capability-gated)
uv sync --extra ai-pydantic     # PydanticAI config/metadata adapter
```

- **Internal AI SDK layer:** `src/zolai_tts/ai_sdk/` resolves model/base_url/voice/format from CLI > config YAML > env > defaults and provides redaction-safe config views.
- **OpenAI-compatible layer:** uses `openai` SDK against OpenRouter or other OpenAI-compatible `/audio/speech` endpoints (`--base-url`).
- **LiteLLM/PydanticAI:** optional, lazy, capability-gated adapters for broader model/config wiring; TTS execution support depends on selected backend/model.
- **OpenCode/Ollama local wiring:** for OpenAI-compatible local endpoints, set provider `openrouter`-style base URL/model/voice via CLI or config (e.g. `--base-url http://localhost:11434/v1 --model <local-model>` where endpoint supports `/audio/speech`). Dry-run works without keys/network; live support depends on local endpoint capabilities.

- Accepted `--language` values: `ted`, `zolai`, `zomi`, `en`. **Mizo is not used.**
- Gemini/OpenRouter have **no native Tedim/Zolai/Zomi TTS support**; these requests are experimental, are not ZVS 2018 ground truth, and emit warnings. Do not ship them as the community voice — use Piper.
- Hosted provider free tiers/credits/quotas are limited and policies vary; **there is no unlimited-free path**. Gemini free-tier content may be used to improve Google products. Do not send community text or voice data without informed consent and a license decision.
- Keys are read only from environment at synthesis time (`ZOLAI_TTS_GEMINI_API_KEY`/`GEMINI_API_KEY`, `ZOLAI_TTS_OPENROUTER_API_KEY`/`OPENROUTER_API_KEY`). Imports make no network calls; dry-run makes no network calls.
- Live smoke tests are opt-in (`gemini-smoke --live`, `openrouter-smoke --live`) and use quota/credits.

## Data and Licensing

- **Code license:** TBD — decide after reviewing dependency licenses and intended distribution.
- **Dataset license:** TBD per dataset/source. Do not commit audio or text without clear permission and provenance.
- **Model license:** TBD per trained checkpoint; document upstream base model/data licenses.

See [docs/dataset-guidelines.md](docs/dataset-guidelines.md).

## Security

See [SECURITY.md](SECURITY.md). Do not commit API keys, tokens, private speaker data, or unpublished recordings.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## Related Zolai Projects

- [zolai-core](https://github.com/Zolai-AI/zolai-core) — language resources and linguistic infrastructure
- [zolai-datasets](https://github.com/Zolai-AI/zolai-datasets) — bilingual corpora and datasets
- [zolai-training](https://github.com/Zolai-AI/zolai-training) — LoRA/QLoRA fine-tuning
- [zolai-wiki](https://github.com/Zolai-AI/zolai-wiki) — grammar, vocabulary, curriculum knowledge base
