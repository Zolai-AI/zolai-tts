"""English-voice pronunciation bridge: ZVS orthography → Piper raw phonemes.

Covers the tables (phonetics_ipa.md §2-§3, tedim_pau §3-§4, §11), the
[[…]] block output, pronoun handling, voice-inventory fallbacks, tone-mark
accounting, and the hosted respelling mode.
"""

from __future__ import annotations

import pytest

from zolai_tts.frontend.bridge import (
    CONSONANTS,
    DIGRAPHS,
    PRONUN_LEXICON,
    VOWELS,
    ZOLAI_LANGUAGE_CODES,
    bridge,
    respell,
)

# Symbols verified present in every installed official English Piper voice
# phoneme_id_map (2026-11-25 sweep of en_US/en_GB medium/low/high voices).
COMMON_EN_PHONEMES = set(" abdefhijklmnoprstuvwzæøŋœɐɑɒɔəɛɜɠɡɪɫɬɯɱɲʃʈʋʌʐʒʔʕʙʜʝʟβθχɾʰˈˌːˑ↑↓") | {
    "ʊ",
    "ɹ",
    "ɕ",
    "ɨ",
    "ʉ",
    "ɚ",
    "ɝ",
}


def test_every_bridge_output_symbol_is_in_the_common_inventory() -> None:
    values = (
        set("".join(DIGRAPHS.values()))
        | set("".join(CONSONANTS.values()))
        | set("".join(VOWELS.values()))
        | set("".join(PRONUN_LEXICON.values()))
        | {" ", "ʔ", "ː", "ˈ"}
    )
    assert values <= COMMON_EN_PHONEMES, sorted(values - COMMON_EN_PHONEMES)


def test_pronouns_and_markers_get_glottal_clean_attacks() -> None:
    # Attested verse (MRK 6:42): ergative `in` and plural `uh` get glottal attacks.
    result = bridge("Amaute khempeuh in ne-in a kham uh hi.")
    assert result.words == {
        "amaute": "amaʊte",
        "khempeuh": "kʰempeuh",
        "in": "ʔin",
        "ne-in": "ne in",
        "a": "a",
        "kham": "kʰam",
        "uh": "ʔuh",
        "hi": "hi",
    }
    assert result.text == (
        "[[amaʊte]] [[kʰempeuh]] [[ʔin]] [[ne in]] [[a]] [[kʰam]] [[ʔuh]] [[hi]]."
    )
    assert result.bridged is True


def test_aspirated_series_never_becomes_english_friction() -> None:
    assert bridge("khat").words["khat"] == "kʰat"
    assert bridge("thum").words["thum"] == "tʰum"  # never /θ/
    assert bridge("phah").words["phah"] == "pʰah"
    assert bridge("sawm").words["sawm"] == "saʊm"


def test_velar_nasal_diphthongs_and_affricates() -> None:
    assert bridge("ngai").words["ngai"] == "ŋaɪ"
    assert bridge("leit").words["leit"] == "leɪt"
    assert bridge("loi").words["loi"] == "lɔɪ"
    assert bridge("cilin").words["cilin"] == "tɕilin"
    assert bridge("rual").words["rual"] == "ɾual"  # tap r, kept vowel sequence


def test_o_rule_final_glide_mid_word_pure() -> None:
    assert bridge("hong").words["hong"] == "hoŋ"  # before a coda: pure o
    assert bridge("lo").words["lo"] == "loʊ"  # final: ZVS glide
    assert bridge("kamsinlo!").words["kamsinlo"] == "kamsinloʊ"


def test_long_vowels_and_pawfi_glottal() -> None:
    assert bridge("thaak").words["thaak"] == "tʰaːk"
    assert bridge("na'ng").words["na'ng"] == "naʔŋ"
    assert bridge("vaan").words["vaan"] == "vaːn"


def test_compound_hyphen_stays_one_word_with_boundary() -> None:
    assert bridge("pa-khoi").words["pa-khoi"] == "pa kʰɔɪ"


def test_numbers_and_punctuation_stay_outside_blocks() -> None:
    result = bridge("Kum 2018' kum hi.")
    assert result.text == "[[kum]] 2018' [[kum]] [[hi]]."


def test_non_latin_text_is_left_alone() -> None:
    result = bridge("ᐊᐃᐱ")
    assert result.text == "ᐊᐃᐱ"
    assert result.bridged is False and result.words == {}


def test_lexicon_override_beats_rules() -> None:
    result = bridge("li", lexicon={"li": "liː"})
    assert result.words["li"] == "liː"


def test_tone_marks_counted_and_optionally_stressed() -> None:
    off = bridge("Kám hi.", tone="off")
    assert off.words["kám"] == "kam" and off.tone_marks == 1
    stress = bridge("Kám hi.", tone="stress")
    assert "ˈa" in stress.words["kám"] and stress.tone_marks == 1
    with pytest.raises(ValueError, match="tone"):
        bridge("hi", tone="magic")


def test_unsupported_phonemes_fall_back_for_the_target_voice() -> None:
    # en_GB-alan-low has no 'ʰ': kʰ → kh (audible h release), reported unsupported.
    without_aspiration = frozenset(COMMON_EN_PHONEMES) - {"ʰ"}
    result = bridge("khua", supported=without_aspiration)
    assert result.words["khua"] == "khua"
    assert "ʰ" in result.unsupported
    ok = bridge("khua", supported=frozenset(COMMON_EN_PHONEMES))
    assert ok.unsupported == () and ok.words["khua"] == "kʰua"


def test_zolai_language_codes_drive_auto_detection() -> None:
    assert {"ted", "zolai", "zomi"} <= ZOLAI_LANGUAGE_CODES
    assert "en" not in ZOLAI_LANGUAGE_CODES


# --- hosted respelling --------------------------------------------------------


def test_respell_avoids_english_th_and_keeps_pure_i() -> None:
    assert respell("thla") == "tla"
    assert respell("kei") == "kay"
    assert respell("hi") == "hee"


def test_respell_caps_and_punctuation_survive() -> None:
    assert respell("Kamsinlo!") == "Kamseenloh!"
    assert respell("Sawm li khat.") == "Sowm lee kat."


def test_respell_is_text_level() -> None:
    # "Jesus wept." (JHN 11:35) — hosted-provider English-style respelling hint.
    assert respell("Tua ciangin Jesuh zong a kap hi.") == "Tooa ceeangeen Jehsooh zong a kap hee."
