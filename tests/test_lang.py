import pytest

from hukikae import lang as L
from hukikae import reconcile
from hukikae.reconcile import match_lines, says
from hukikae.script import languages_of, upgrade
from hukikae.synth import cer
from hukikae.transcribe import spread_words, words_from_tokens

JA, EN = L.get("ja"), L.get("en")


def tok(text, start, end):
    return {"text": text, "start": start, "end": end}


def test_a_dub_line_is_measured_in_its_languages_unit():
    assert L.length("こんにちは", JA) == 5
    # small kana join the kana before them; punctuation and tags are not said
    assert L.length("<sigh>ちょっと、まって！", JA) == 6
    assert L.length("きょう、ファイトー", JA) == 6
    assert L.length("wel·come to the ci·ty", EN) == 6
    assert L.length("<laugh> wel·come, friend!", EN) == 3  # tags and punctuation are not syllables
    assert L.length("你好，世界！", L.get("zh")) == 4
    assert L.length("안녕 하세요", L.get("ko")) == 5


def test_a_region_picks_the_voices_and_names_find_languages():
    assert L.get("pt-PT").tts == "pt-PT" and L.get("pt").tts == "pt-BR"
    assert L.get("Japanese") is JA
    with pytest.raises(ValueError):
        L.get("xx")


def test_japanese_tokens_become_one_word_per_character():
    # Parakeet's Japanese model: "こりゃかなり不気味だぜ。" with "かな" as one token
    tokens = [tok("", 0.6, 0.84), tok("こ", 0.84, 1.08), tok("かな", 1.88, 2.2), tok("り", 2.2, 2.52), tok("。", 3.8, 3.8)]
    words = words_from_tokens(tokens, spaced=False)
    assert [w["text"] for w in words] == ["こ", "か", "な", "り"]
    assert (words[1]["start"], words[1]["end"], words[2]["start"], words[2]["end"]) == (1.88, 2.04, 2.04, 2.2)


def test_untimed_words_are_spread_by_their_letters():
    words = spread_words("Hi, everyone!", 1.0, 2.0)
    assert [w["text"] for w in words] == ["Hi,", "everyone!"]
    assert words[0]["end"] == pytest.approx(1.2) and words[1]["end"] == pytest.approx(2.0)


def test_a_japanese_line_takes_the_times_of_the_characters_quoted_for_it(monkeypatch):
    heard = [{"text": c, "start": 10.0 + 0.1 * k, "end": 10.1 + 0.1 * k, "source": "stem"}
             for k, c in enumerate("えっだいじょうぶですか")]
    monkeypatch.setattr(reconcile, "ask_matches", lambda prompt: [
        {"line": 0, "parts": [{"segment": 0, "text": "だいじょうぶですか"}], "missing_start": "", "missing_end": ""}])
    utts = [{"text": "大丈夫ですか？", "start": 9.0, "end": 10.0, "speaker": "a", "kind": "speech"}]
    times, _ = match_lines(utts, heard, JA)  # Gemini wrote kanji, Parakeet kana
    assert times[0]["start"] == pytest.approx(10.2) and times[0]["end"] == pytest.approx(11.1)
    assert says("大丈夫ですか", list("じょうぶですか"), JA) and not says("大丈夫ですか", ["す", "か"], JA)
    assert not says("ですか", ["か", "で"], JA)  # the characters must come in the line's order


def test_a_character_parakeet_wrote_for_other_speech_before_a_line_is_not_part_of_it(monkeypatch):
    # Parakeet wrote 何 for a line it missed, two seconds before となく
    heard = [{"text": c, "start": t, "end": t + 0.15, "source": "stem"}
             for c, t in [("何", 1.2)] + [(c, 3.3 + 0.15 * k) for k, c in enumerate("となく不安定で")]]
    monkeypatch.setattr(reconcile, "ask_matches", lambda prompt: [
        {"line": 0, "parts": [{"segment": 0, "text": "何"}, {"segment": 1, "text": "となく不安定で"}],
         "missing_start": "", "missing_end": ""}])
    utts = [{"text": "なんとなく不安定で", "start": 3.1, "end": 4.5, "speaker": "a", "kind": "speech"}]
    times, _ = match_lines(utts, heard, JA)
    assert times[0]["start"] == pytest.approx(3.3)


def test_scripts_written_before_other_languages_still_read():
    old = {"lines": [{"transcript_en": "Hi.", "ja": "やあ。", "ja_reading": "やあ"}],
           "characters": [{"speaker_id": "a", "dub_persona_ja": "俺"}]}
    s = upgrade(old)
    assert s["lines"][0] == {"transcript": "Hi.", "dub": "やあ。", "reading": "やあ"}
    assert s["characters"][0]["dub_persona"] == "俺"
    assert languages_of(s) == (EN, JA)


def test_reading_check_ignores_case_and_punctuation():
    assert cer("Hello, world!", "hello world") == 0.0
    assert cer("こんにちは。", "こんにちわ") == pytest.approx(0.2)


def test_a_phrase_said_twice_in_a_line_takes_both_places(monkeypatch):
    said = "そうですはいそうです"
    heard = [{"text": c, "start": 1.0 + 0.1 * k, "end": 1.1 + 0.1 * k, "source": "stem"} for k, c in enumerate(said)]
    monkeypatch.setattr(reconcile, "ask_matches", lambda prompt: [
        {"line": 0, "parts": [{"segment": 0, "text": "そうです"}, {"segment": 0, "text": "そうです"}],
         "missing_start": "", "missing_end": ""}])
    line = {"text": "そうです、そうです", "start": 1.0, "end": 2.0, "speaker": "a", "kind": "speech"}
    times, _ = match_lines([line], heard, L.get("ja"))
    assert (times[0]["start"], round(times[0]["end"], 3)) == (1.0, 2.0)
