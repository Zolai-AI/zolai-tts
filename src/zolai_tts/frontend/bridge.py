"""Zolai → English-voice pronunciation bridge (no retraining needed).

The problem
-----------
The installed Piper voices are English models (``rhasspy/piper-voices``,
``en_US``/``en_GB``).  Fed Zolai text directly, their espeak-ng G2P reads it
with English phonotactics: ``kei`` becomes /kiː/, ``thla`` becomes /θlæ/,
``ngai`` becomes /nɡaɪ/, and ``o`` loses the ZVS-required /oʊ/ glide.

The bridge
----------
Piper's espeak-type voices accept **raw phoneme blocks**: text wrapped in
``[[ ... ]]`` skips the English G2P and every codepoint inside is looked up
directly in the voice's ``phoneme_id_map``.  This module maps ZVS 2018
orthography onto IPA phonemes that exist in the English voice inventories, so
an English voice speaks Zolai segmentally correctly — aspirated stops
(``kʰ tʰ pʰ``), velar nasal ``ŋ``, the ``oʊ`` rule, the ``aʊ`` of ``aw``,
tap ``ɾ``, glottal ``ʔ`` for the pawfi — instead of guessing.

Ground truth (cited, not invented)
----------------------------------
* ``zolai-wiki/linguistics/phonetics_ipa.md`` §2.1-2.2 (consonants, digraphs),
  §3 (vowels/length/diphthongs), §6 (longest-match tokenization, apostrophe =
  glottal stop, unknown graphemes must not be silently guessed).
* ``zolai-wiki/linguistics/tedim_pau_language_reference.md`` §3 (``o`` is
  always ``/oʊ/``; syllable ``(C)V(V)(C)T``), §4 (pronoun inventory).
* ``zolai-core/docs/ZOLAI_SYLLABLE_DESIGN.md`` §2.1, 4.3, 4.4 (grapheme units).

Honest limitations
------------------
* **Lexical tone cannot be carried by an English voice.** The voice has no
  tone phonemes; ``tone="stress"`` is only a crude prominence approximation
  (``á → ˈa``) for analysis-marked text and is off by default. Real tone
  requires a trained Zolai voice (Record & Contribute pipeline in the studio).
* Vowel length is approximated with ``ː``; the model's English training may
  undershoot the contrast.
* Pure numbers/punctuation stay outside the block so espeak still reads them
  as English words ("1977" → "nineteen seventy seven"), preserving sentence
  prosody at ``. , ! ? ; :`` boundaries.

Usage
-----
    from zolai_tts.frontend.bridge import bridge, respell

    # Attested Bible sentences (source: data/zolai.db bible_verses, zo_tedim2010).
    result = bridge("Tua ciangin Jesuh zong a kap hi.")   # "Jesus wept." (JHN 11:35)
    result.text        # '[[tua]] [[tɕiaŋin]] [[dʒesuh]] [[zoŋ]] [[a]] [[kap]] [[hi]].'
    result.words       # {'tua': 'tua', 'ciangin': 'tɕiaŋin', 'zong': 'zoŋ', ...}

    # Ergative 'in' and plural 'uh' get glottal attacks (MRK 6:42):
    bridge("Amaute khempeuh in ne-in a kham uh hi.").text
    #   '[[amaʊte]] [[kʰempeuh]] [[ʔin]] [[ne in]] [[a]] [[kʰam]] [[ʔuh]] [[hi]].'

    respell("Tua ciangin Jesuh zong a kap hi.")  # English-style hint for hosted models

Grounded examples (learned from the corpus, not invented)
--------------------------------------------------------
| Zolai (zo_tedim2010)            | English (KJV)                     | Ref      |
|---------------------------------|-----------------------------------|----------|
| `Tua ciangin Jesuh zong a kap hi.` | Jesus wept.                      | JHN 11:35 |
| `Amaute khempeuh in ne-in a kham uh hi.` | they all ate, and were filled | MRK 6:42 |
| `thuhilhnate simmawhbawl kei un.` | Despise not prophesyings.         | 1TH 5:20 |
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field

#: Language codes that mean "this text is Zolai and needs the bridge".
#: ``ctd`` is the ISO 639-3 code for Tedim (Tedim Zolai / Zomi). All other
#: spellings are aliases that normalize to ``ctd``.
LANGUAGE_ALIASES = {
    "ctd": "ctd",
    "ted": "ctd",
    "tedim": "ctd",
    "zolai": "ctd",
    "zomi": "ctd",
    "zo": "ctd",
    "pau": "ctd",
    "zom": "ctd",
}

ZOLAI_LANGUAGE_CODES = frozenset(LANGUAGE_ALIASES)


def normalize_language(language, default="ctd"):
    """Normalize any accepted Zolai language spelling to the canonical ``ctd``.

    Zolai aliases (``ted``, ``zolai``, ``zomi`` …) map to ``ctd``. Empty input
    falls back to ``default`` (``ctd``). Non-Zolai codes (``en``, ``my``) are
    preserved as-is so they are not run through the Zolai bridge/respell pipeline
    and are synthesized natively instead.
    """
    if not language:
        return default
    key = str(language).strip().lower()
    if key in LANGUAGE_ALIASES:
        return "ctd"
    return key

# --- grapheme → IPA tables (see module docstring for sources) ---------------

#: Consonant digraphs, longest-match first. Values use only symbols verified
#: present in the installed English voice id maps (see tests/test_bridge.py).
DIGRAPHS: Mapping[str, str] = {
    "ng": "ŋ",  # velar nasal (phonetics_ipa §2.2)
    "kh": "kʰ",  # aspirated k — ZVS writes the /x~kʰ/ series as kh (§2.2)
    "th": "tʰ",  # aspirated t — NOT English /θ/ (§2.2, the big trap)
    "ch": "tʃʰ",  # aspirated affricate (§2.2); 't' + 'ʃ' + 'ʰ'
    "ph": "pʰ",  # aspirated p (§2.2)
    "gh": "ɡʰ",  # voiced aspirated (ZVS digraph set; 'ɡ' = IPA script g)
    "bh": "bʰ",  # voiced aspirated b (ZVS digraph set)
    "hl": "ɬ",  # voiceless lateral (phonetics_ipa §2.2, legacy texts)
    "aw": "aʊ",  # vowel-grapheme unit (ZOLAI_SYLLABLE_DESIGN §4.3)
    # Falling diphthongs as SINGLE beats: phonetics_ipa §3.3. Raw-phoneme
    # blocks give the model one vowel gesture per pair, not "ah-ee" two beats.
    "ai": "aɪ",  # like English "eye"
    "ei": "eɪ",  # like English "say"
    "au": "aʊ",  # like English "now"
    "oi": "ɔɪ",  # like English "boy"
}

#: Backward-compatible alias used by frontend.ipa_research.
DIGRAPH_IPA: Mapping[str, str] = DIGRAPHS

#: Single consonant letters. Loan/rare letters follow phonetics_ipa §2.3.
CONSONANTS: Mapping[str, str] = {
    "b": "b",
    "c": "tɕ",  # /t͡ɕ/ alveolo-palatal affricate (§2.1); tie bar not in id map
    "d": "d",
    "f": "f",
    "g": "ɡ",
    "h": "h",
    "j": "dʒ",  # /d͡ʒ/ loan (§2.1)
    "k": "k",
    "l": "l",
    "m": "m",
    "n": "n",
    "p": "p",
    "q": "k",  # loan (§2.3)
    "r": "ɾ",  # tap, "commonly a tap [ɾ] in casual speech" (§2.1 note)
    "s": "s",
    "t": "t",
    "v": "v",
    "w": "w",
    "x": "ks",  # loan (§2.3)
    "y": "j",  # glide (§2.3)
    "z": "z",
}

#: Monophthongs. ``o`` follows the ZVS critical rule (always /oʊ/) but keeps
#: a pure ``o`` before another vowel, where it is the first half of a vowel
#: sequence (``loi`` = /loi/, not /loʊi/; phonetics_ipa §3.3).
VOWELS: Mapping[str, str] = {
    "a": "a",
    "e": "e",
    "i": "i",
    "o": "oʊ",
    "u": "u",
}
_VOWEL_LETTERS = frozenset("aeiou")

#: Fallbacks when a voice id map lacks a symbol (e.g. en_GB-alan-low has no
#: 'ʰ'). Piper silently skips unknown phonemes; we substitute instead.
PHONEME_FALLBACKS: Mapping[str, str] = {
    "ʰ": "h",  # aspiration → audible release h rather than a lost contrast
    "ɕ": "ʃ",  # palatal affricate part → postalveolar
    "ɬ": "ɫ",  # voiceless lateral → velularized l if ɬ absent (ɫ is in maps)
    "ɾ": "ɹ",  # tap → approximant
    "ʔ": "h",  # glottal stop → closest glottal in the map
    "ɡ": "g",  # script g → ASCII g if a map only carries the plain letter
}

#: Tone diacritics (same set as zolai_tts.frontend.g2p).
_TONE_ACUTE = "\u0301"  # high  → ˈ (stress approximation)
_TONE_GRAVE = "\u0300"  # low   → left unmarked (English default pitch)
_TONE_CIRC = "\u0302"  # falling → ˈ approximation
_TONE_MACRON = "\u0304"  # long  → ː
_TONE_DOUBLE = "\u030b"  # long  → ː
_TONE_MARKS = frozenset({_TONE_ACUTE, _TONE_GRAVE, _TONE_CIRC, _TONE_MACRON, _TONE_DOUBLE})

#: Pawfi (apostrophe) = glottal stop marker (phonetics_ipa §6.2,
#: tedim_pau_language_reference §11).
_GLOTTAL = {"'", "\u2019"}

#: Grapheme scan order: longest first (phonetics_ipa §6.1).
_SCAN_ORDER: tuple[str, ...] = tuple(
    sorted(set(DIGRAPHS) | set(CONSONANTS) | set(VOWELS), key=len, reverse=True)
)

# --- lexicon -----------------------------------------------------------------

#: High-frequency pronouns/particles with an explicit glottal attack so an
#: English model does not glide them ("in" the ergative marker reads /ʔin/,
#: never /ɪn/; "it" love never /ɪt/ "it"). Sources: tedim_pau §4, §11;
#: phonetics_ipa §3.1.  Callers may pass extra entries via ``lexicon=``.
PRONUN_LEXICON: Mapping[str, str] = {
    "i": "ʔi",  # 1st person inclusive plural "we (incl. you)" (§4)
    "in": "ʔin",  # ergative agent marker (§4 — a marker, not a pronoun)
    "it": "ʔit",  # "to love" (dictionary) — never English /ɪt/
    "uh": "ʔuh",  # plural suffix (§4)
    "ei": "ʔeɪ",  # "we" (§4; DB: inclusive) — same eɪ beat as "ei" (§3.3)
    "eng": "ʔeŋ",  # variant 1sg marker in some registers
}

# --- results ------------------------------------------------------------------


@dataclass(frozen=True)
class BridgeResult:
    """Bridged text plus an audit trail of what happened."""

    text: str
    #: Surface word (case-folded) → IPA string actually sent inside ``[[…]]``.
    words: dict[str, str] = field(default_factory=dict)
    #: Symbols that the target voice cannot represent (after fallbacks).
    unsupported: tuple[str, ...] = ()
    #: Count of tone diacritics seen (dropped, or approximated in stress mode).
    tone_marks: int = 0
    #: True when at least one word was rewritten as a phoneme block.
    bridged: bool = False


def _word_to_ipa(
    word: str,
    *,
    tone: str,
    tone_marks: list[int],
    lexicon: Mapping[str, str],
) -> str | None:
    """Longest-match grapheme scan of one alphabetic word → IPA string.

    Returns ``None`` when the word contains no letters (it stays as plain
    text so espeak reads numbers/symbols as English).
    """
    lowered = word.lower()
    if lowered in lexicon:
        return lexicon[lowered]
    # Whole-word digraph check first (e.g. "ng" as its own token).
    if lowered in DIGRAPHS:
        return DIGRAPHS[lowered]

    normalized = unicodedata.normalize("NFD", word)
    out: list[str] = []
    vowel_positions: list[int] = []
    has_letter = False
    i = 0
    n = len(normalized)
    while i < n:
        ch = normalized[i]
        # Combining tone marks attach to the previous vowel.
        if unicodedata.combining(ch) and ch in _TONE_MARKS:
            tone_marks.append(1)
            if tone == "stress":
                if ch in (_TONE_MACRON, _TONE_DOUBLE):
                    out.append("ː")
                elif ch in (_TONE_ACUTE, _TONE_CIRC) and vowel_positions:
                    j = vowel_positions[-1]
                    if not out[j].startswith("ˈ"):
                        out[j] = "ˈ" + out[j]
            # grave/low: English default, nothing asserted
            i += 1
            continue
        if ch in _GLOTTAL:
            out.append("ʔ")
            i += 1
            continue
        if ch == "-":
            # Compound joiner (pa-khoi is one word): keep as phoneme boundary.
            out.append(" ")
            i += 1
            continue
        pair = normalized[i : i + 2]
        pair_key = pair.lower()
        if pair_key in DIGRAPHS:
            out.append(DIGRAPHS[pair_key])
            if pair_key[0] in _VOWEL_LETTERS:
                vowel_positions.append(len(out) - 1)
            has_letter = True
            i += 2
            continue
        key = ch.lower()
        if key in VOWELS:
            ipa = VOWELS[key]
            if key == "o":
                # ZVS "o = /oʊ/" applies to open-syllable/final position; a
                # mid-word o before a consonant stays a pure vowel ("hong"
                # = /hoŋ/, not /hoʊŋ/; phonetics_ipa §3.1 /o/~/oʊ/).
                ipa = "oʊ" if i + 1 >= n else "o"
            # Long vowel: next letter identical (aa/ee/ii/uu) → ː
            if i + 1 < n and normalized[i + 1].lower() == key:
                # oo → oː (long o = /oː/ per phonetics_ipa §3.2).
                ipa = "oː" if key == "o" else ipa.rstrip("ʊ") + "ː"
                i += 1
            out.append(ipa)
            vowel_positions.append(len(out) - 1)
            has_letter = True
            i += 1
            continue
        if key in CONSONANTS:
            out.append(CONSONANTS[key])
            has_letter = True
            i += 1
            continue
        if not ch.isalnum():
            # Stray punctuation inside a token: keep outside the block later.
            out.append(ch)
            i += 1
            continue
        # Unknown alphanumeric (accented letter we do not model, etc.):
        # keep the NFC base letter if it maps, else pass through for
        # unsupported reporting (never silently guessed, phonetics_ipa §6.4).
        base = unicodedata.normalize("NFD", ch)[0].lower()
        out.append(base if base in CONSONANTS or base in VOWELS else ch)
        has_letter = has_letter or ch.isalpha()
        i += 1
    if not has_letter:
        return None
    return "".join(out).strip()


def _filter_supported(ipa: str, supported: frozenset[str] | None) -> tuple[str, set[str]]:
    """Map any phoneme the target voice lacks through PHONEME_FALLBACKS."""
    if supported is None:
        return ipa, set()
    missing: set[str] = set()
    out: list[str] = []
    for ch in ipa:
        if ch in supported or ch == " ":
            out.append(ch)
            continue
        fb = PHONEME_FALLBACKS.get(ch)
        if fb and all(c in supported or c == " " for c in fb):
            out.append(fb)
            missing.add(ch)
        else:
            missing.add(ch)  # piper will warn + skip it
    return "".join(out), missing


def bridge(
    text: str,
    *,
    supported: frozenset[str] | None = None,
    lexicon: Mapping[str, str] | None = None,
    tone: str = "off",
) -> BridgeResult:
    """Convert Zolai text into Piper ``[[…]]`` raw-phoneme form.

    Args:
        text: Zolai text (ZVS 2018 orthography; case-insensitive).
        supported: phonemes the target voice's id map contains; when given,
            missing symbols are substituted via :data:`PHONEME_FALLBACKS`.
        lexicon: word → IPA overrides merged over :data:`PRONUN_LEXICON`.
        tone: ``"off"`` (drop analysis tone marks, count them) or
            ``"stress"`` (crude prominence approximation — not real tone).

    Returns:
        BridgeResult with the piper-ready string and the word→IPA audit map.
    """
    if tone not in ("off", "stress"):
        raise ValueError(f"tone must be 'off' or 'stress', got {tone!r}")
    overrides: dict[str, str] = dict(PRONUN_LEXICON)
    if lexicon:
        overrides.update({str(k).casefold(): str(v) for k, v in lexicon.items()})

    tone_marks: list[int] = []
    words: dict[str, str] = {}
    unsupported: set[str] = set()

    # Split into (word, trailing-punctuation) chunks on whitespace.
    pieces: list[str] = []
    for token in re.split(r"(\s+)", text):
        if token.strip() == "":
            pieces.append(token)
            continue
        # Separate leading/trailing punctuation from the alphabetic core.
        m = re.match(
            r"^([^A-Za-z0-9'\u2019\u00c0-\u024F]*)(.*?)([^A-Za-z0-9'\u2019\u00c0-\u024F]*)$",
            token,
            flags=re.DOTALL,
        )
        lead, core, trail = (m.group(1), m.group(2), m.group(3)) if m else ("", token, "")
        if not core:
            pieces.append(token)
            continue
        ipa = _word_to_ipa(core, tone=tone, tone_marks=tone_marks, lexicon=overrides)
        if ipa is None:
            pieces.append(token)  # digits/symbols → let espeak read them
            continue
        ipa, missing = _filter_supported(ipa, supported)
        unsupported |= missing
        words[core.lower()] = ipa
        pieces.append(f"{lead}[[{ipa}]]{trail}")

    out = "".join(pieces)
    return BridgeResult(
        text=out,
        words=words,
        unsupported=tuple(sorted(unsupported)),
        tone_marks=len(tone_marks),
        bridged=bool(words),
    )


# --- hosted-provider respelling ----------------------------------------------

#: English-intuitive respelling of Zolai graphemes for hosted models
#: (Gemini/OpenRouter read plain text). Deliberately cruder than the IPA
#: bridge: it only steers the worst misreadings (``th`` → ``t`` instead of
#: English /θ/; ``o`` → ``oh``). Marked experimental everywhere it is used.
#: Two-letter vowel sequences come first so ``ei`` never renders as ``e``+``ee``.
_RESPELL_MAP: Mapping[str, str] = {
    # digraph consonants
    "ng": "ng",
    "kh": "k",
    "th": "t",  # aspirated t, never the English "th"
    "ch": "ch",
    "ph": "p",
    "gh": "g",
    "bh": "b",
    "hl": "hl",
    # vowel sequences / long vowels
    "aw": "ow",
    "ai": "eye",
    "ei": "ay",
    "au": "ow",
    "oi": "oy",
    "ui": "oo-ee",
    "ii": "ee",
    "oo": "oh",  # long o: English "oh" carries the /oʊ/ glide
    "uu": "oo",
    "aa": "ah",
    "ee": "eh",
    # single vowels
    "a": "a",
    "e": "eh",
    "i": "ee",  # Zolai i is always /i/, never English /ɪ/
    "o": "oh",  # word-final /oʊ/; mid-word stays plain below
    "u": "oo",
}


def _respell_word(word: str) -> str:
    lowered = word.lower()
    if lowered in PRONUN_LEXICON:
        return word  # glottal-marked pronouns read fine as spelled
    out: list[str] = []
    i = 0
    n = len(word)
    alpha_positions = [k for k, c in enumerate(word) if c.isalpha()]
    last_alpha = alpha_positions[-1] if alpha_positions else -1
    while i < n:
        pair = word[i : i + 2].lower()
        if pair in _RESPELL_MAP:
            out.append(_RESPELL_MAP[pair])
            i += 2
            continue
        single = word[i].lower()
        if single == "o":
            # final o glides (ZVS /oʊ/ = "oh"); mid-word o stays plain
            out.append("oh" if i == last_alpha else "o")
            i += 1
            continue
        if single in _RESPELL_MAP or single in CONSONANTS:
            out.append(_RESPELL_MAP.get(single, single))
            i += 1
            continue
        out.append(word[i])
        i += 1
    joined = "".join(out)
    # i→"ee" / u→"oo" expansions double up real consonant letters
    # ("inn" → "eenn"): collapse the doubled consonant back.
    joined = re.sub(r"([bcdfghjklmnpqrstvwxyz])\1", r"\1", joined)
    if word[:1].isupper() and joined[:1].islower():
        joined = joined[0].upper() + joined[1:]
    return joined


def respell(text: str) -> str:
    """English-style respelling of Zolai text for hosted providers.

    Same source tables as :func:`bridge`, but the output is plain letters an
    English text model reads with approximately Zolai sounds. This is a hint,
    not a transcription; hosted providers are experimental for Zolai.
    """
    return "".join(
        _respell_word(token) if any(c.isalpha() for c in token) else token
        for token in re.split(r"(\s+)", text)
        if token != ""
    )
