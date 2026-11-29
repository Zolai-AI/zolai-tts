# Tedim/Zolai Pronunciation Notes

**Status:** DRAFT — validate with language experts/community.

## Ground Rules

- Follow **ZVS 2018** orthography.
- Document exceptions and dialect variation explicitly; do not silently normalize away meaningful variation.
- Prefer reversible normalization when uncertainty exists.
- Treat `ng`, `kh`, `th`, etc. as single orthographic units for phoneme mapping.

## Core Sound Map (ZVS-aligned)

These mappings are the **engineering bridge** used by `frontend/bridge.py` for
Piper English voices. They are provisionally verified against
`zolai-wiki/linguistics/phonetics_ipa.md` and `tedim_pau_language_reference.md`,
but they are **not linguistically canonical** until community/expert review.

| ZVS Unit | IPA (bridge) | Status | Notes |
|---|---|---|---|
| `a` | `a` | IMPLEMENTED | Vowel nucleus. |
| `aw` | `ɔ` | IMPLEMENTED | Vowel nucleus. |
| `b` | `b` | IMPLEMENTED | Voiced bilabial stop. |
| `c` | `tɕ` | IMPLEMENTED | Often rendered `ch/jh`-like in English approximations. |
| `d` | `d` | IMPLEMENTED | Voiced alveolar stop. |
| `e` | `e` | IMPLEMENTED | Vowel nucleus. |
| `f` | `f` | IMPLEMENTED | Loanword/passthrough. |
| `g` | `ɡ` | IMPLEMENTED | Voiced velar stop. |
| `h` | `h` | IMPLEMENTED | Glottal fricative. |
| `i` | `i` | IMPLEMENTED | Vowel nucleus. |
| `j` | `dʒ` | IMPLEMENTED | Loanword/passthrough. |
| `k` | `k` | IMPLEMENTED | Voiceless velar stop. |
| `l` | `l` | IMPLEMENTED | Lateral. |
| `m` | `m` | IMPLEMENTED | Nasal. |
| `n` | `n` | IMPLEMENTED | Nasal. |
| `o` | `o` | IMPLEMENTED | Vowel nucleus. |
| `p` | `p` | IMPLEMENTED | Voiceless bilabial stop. |
| `r` | `r` | IMPLEMENTED | Tap/trill approximation. |
| `s` | `s` | IMPLEMENTED | Voiceless alveolar fricative. |
| `t` | `t` | IMPLEMENTED | Voiceless alveolar stop. |
| `u` | `u` | IMPLEMENTED | Vowel nucleus. |
| `v` | `v` | IMPLEMENTED | Voiced labiodental fricative. |
| `w` | `w` | IMPLEMENTED | Approximant. |
| `y` | `j` | IMPLEMENTED | Palatal approximant. |
| `z` | `z` | IMPLEMENTED | Voiced alveolar fricative. |
| `ng` | `ŋ` | IMPLEMENTED | Digraph; single unit. |
| `kh` | `kʰ` | IMPLEMENTED | Aspirated velar stop. |
| `th` | `tʰ` | IMPLEMENTED | Aspirated alveolar stop. |
| `ph` | `pʰ` | IMPLEMENTED | Aspirated bilabial stop. |
| `ch` | `tɕʰ` | IMPLEMENTED | Aspirated affricate. |
| `gh` | `ɣ` | IMPLEMENTED | Voiced velar fricative (placeholder quality, needs review). |
| `bh` | `bʱ` | IMPLEMENTED | Breathy voiced bilabial (placeholder quality, needs review). |

## Tone Marks

- `stress`: pre-vowel stress marker `ˈ` (approximation, not real tone contour).
- `none`: tone marks stripped.

Real Zolai tone is lexical/prosodic and not fully represented by this bridge.
See `phonetics_ipa.md` for the 4-category tone description.

## How It's Used

- **Piper (local English voices):** `frontend/bridge.py` converts Zolai text to
  espeak-ng raw phoneme blocks `[[ ... ]]` via `bridge()` / `piper_phonemes()`.
  The Piper provider auto-applies this when `language` is a Zolai code (`ted`/`zol`/`zom`/`zot`/`ctd`).
- **Hosted providers (OpenRouter/Gemini):** `respell()` produces an English-style
  respelling hint. This is experimental and provider-dependent.
- **MMS-TTS:** uses its own `ctd` checkpoint; no bridge applied.

## Open Questions

- Dialect-specific exceptions (Khuano vs Haupi etc.).
- Tone contour representation beyond stress approximation.
- `gh` and `bh` IPA quality - need native speaker validation.
- Nasalization and vowel length markers in orthography.

## References

- `src/zolai_tts/frontend/bridge.py` — engineering IPA bridge (Piper raw phonemes).
- `src/zolai_tts/frontend/ipa_research.py` — digraph mapping table (sourced from bridge).
- `zolai-wiki/linguistics/phonetics_ipa.md` — canonical IPA reference.
- `zolai-wiki/linguistics/tedim_pau_language_reference.md` — language reference.
- `zolai-core/docs/ZOLAI_SYLLABLE_DESIGN.md` — syllable structure ground truth.
