import threading
import time
from pathlib import Path

import numpy as np

from hukikae import lang as L
from hukikae import reconcile
from hukikae.reconcile import (
    HOP,
    SR,
    Lookup,
    build,
    loud_db,
    match_lines,
    merge_word_lists,
    norm,
    quoted,
    similar,
    split_words,
    written,
)


def w(text, start, end):
    return {"text": text, "start": start, "end": end, "source": "stem"}


def utt(text, start, end, speaker="a", kind="speech"):
    return {"text": text, "start": start, "end": end, "speaker": speaker, "kind": kind}


def test_spellings_that_sound_alike_match():
    assert similar("thom", "tom") and similar("know", "no") and similar("overwrite", "override")
    assert not similar("door", "what") and not similar("i", "a")
    assert not similar("two", "top")  # placed "Two minutes" on "Spear at top" two seconds later


def test_a_word_right_after_a_stem_word_is_kept_from_the_next_list():
    stem = [w("left", 340.90, 341.22)]
    bed = [{"text": "two", "start": 341.33, "end": 341.57}, {"text": "left", "start": 340.95, "end": 341.20}]
    words = merge_word_lists(("stem", stem), ("bed", bed))
    assert [(x["text"], x["source"]) for x in words] == [("left", "stem"), ("two", "bed")]


def voice_lookup(bursts, seconds=10.0):
    voice = np.zeros(int(seconds * SR), np.float32)
    rng = np.random.default_rng(4)
    for a, b in bursts:
        voice[int(a * SR):int(b * SR)] = rng.standard_normal(int(b * SR) - int(a * SR)) * 0.1
    return Lookup(voice + 0.001, L.get("en"), Path("."), voice=voice)


def test_a_shout_the_aligner_squeezed_ends_where_its_voice_ends():
    lookup = voice_lookup([(4.0, 5.0)])
    t0, t1 = lookup.fit_to_voice(4.0, 4.15, 3.0, 7.0, 1, aligned=True)
    assert t0 == 4.0 and abs(t1 - 5.0) < 0.05


def test_a_line_neon_placed_early_moves_to_its_voice_without_taking_the_one_before():
    lookup = voice_lookup([(2.0, 2.5), (2.7, 3.7)])  # "Cut!" and right after it "Whoa!"
    t0, t1 = lookup.fit_to_voice(2.4, 2.9, 1.5, 5.0, 1, aligned=False)
    assert abs(t0 - 2.7) < 0.05 and abs(t1 - 3.7) < 0.05


def test_a_word_the_aligner_puts_at_the_edge_of_its_audio_keeps_neons_time(monkeypatch):
    lookup = voice_lookup([(3.0, 5.0)])
    # given 2.30 s to 5.35 s, the aligner put "Out" at the very start of it
    monkeypatch.setattr(reconcile, "force_align", lambda audio, text, lang: [
        {"text": "Out", "start": 0.0, "end": 0.9}, {"text": "of", "start": 0.9, "end": 1.1},
        {"text": "my", "start": 1.1, "end": 1.4}, {"text": "way", "start": 1.4, "end": 2.25}])
    res = {"heard": True, "words_heard": "Out of my way!", "start": 3.05, "end": 4.6}
    found = lookup.place(utt("Out of my way!", 3.0, 4.6), res, 0.0, 2.0, 6.0)
    assert found["start"] == 3.05 and abs(found["end"] - 4.55) < 1e-9


def test_a_line_in_talk_that_never_pauses_keeps_the_time_neon_heard(monkeypatch):
    lookup = voice_lookup([(1.0, 6.0)])  # the line before it runs straight into it
    monkeypatch.setattr(reconcile, "force_align", lambda audio, text, lang: None)
    res = {"heard": True, "words_heard": "そうなんですよ", "start": 4.0, "end": 5.0}
    found = lookup.place(utt("そうなんですよ。", 4.0, 5.0), res, 0.0, 2.5, 6.5)
    assert (found["start"], found["end"]) == (4.0, 5.0)


def test_a_line_whose_aligned_ends_cross_keeps_the_time_neon_heard(monkeypatch, tmp_path):
    lookup = Lookup(np.zeros(10 * SR, np.float32), L.get("en"), tmp_path)
    # given 4.25 s to 6.05 s, the aligner found "Hey" late and put its end at the end of the audio
    monkeypatch.setattr(reconcile, "force_align", lambda audio, text, lang: [{"text": "Hey", "start": 1.2, "end": 1.8}])
    found = lookup.place(utt("Hey!", 5.0, 5.3), {"heard": True, "words_heard": "Hey", "start": 5.0, "end": 5.3},
                         0.0, 4.0, 7.0)
    assert (found["start"], found["end"]) == (5.0, 5.3)


def test_a_word_said_before_a_cut_belongs_to_the_chapter_before_it():
    asr = {"segments": [{"start": 299.6, "end": 299.9, "text": "Yes."}, {"start": 300.1, "end": 300.6, "text": "No."}],
           "words": [w("Yes.", 299.6, 299.9), w("No.", 300.1, 300.6)]}
    here = reconcile.chapter_words(asr, 300.0, 600.0)
    assert [x["text"] for x in here["words"]] == ["No."] and [x["text"] for x in here["segments"]] == ["No."]


def test_a_quote_is_not_found_inside_a_longer_word(monkeypatch):
    neon_quotes(monkeypatch, (0, [(0, "no")], "", ""))
    times, _ = match_lines([utt("No.", 0.3, 0.6)], [w("I", 0.0, 0.2), w("know,", 0.3, 0.6)])
    assert times == [None]


def neon_quotes(monkeypatch, *answers):
    """Neon's matching answers these (line, [(stretch, quote)], missing_start, missing_end)."""
    monkeypatch.setattr(reconcile, "ask_matches", lambda prompt: [
        {"line": k, "parts": [{"segment": i, "text": q} for i, q in parts], "missing_start": a, "missing_end": b}
        for k, parts, a, b in answers])


def test_a_line_takes_the_times_of_what_parakeet_heard_and_room_for_what_it_missed(monkeypatch):
    words = [w("The", 0.1, 0.2), w("door", 0.3, 0.6), w("is", 0.6, 0.7), w("what", 0.8, 1.2), w("Run", 3.0, 3.3)]
    neon_quotes(monkeypatch, (0, [(0, "The door is what")], "", "sir"))  # "locked" misheard, "sir" not heard
    times, used = match_lines([utt("The door is locked, sir", 0.0, 2.0)], words)
    assert times[0]["start"] == 0.1 and abs(times[0]["end"] - 1.5) < 1e-9
    assert used == {0, 1, 2, 3}


def test_a_part_quoted_seconds_apart_from_the_rest_of_the_line_is_not_part_of_it(monkeypatch):
    said = ["to", "Shuttle", "37", "is", "my", "wife", "on", "board"]
    words = [w("Captain", 99.5, 99.9)] + [w(t, 103.0 + 0.3 * k, 103.3 + 0.3 * k) for k, t in enumerate(said)]
    neon_quotes(monkeypatch, (0, [(0, "Captain"), (1, "to Shuttle 37 is my wife on board")], "", ""))
    times, _ = match_lines([utt("Captain to Shuttle 37, is my wife on board?", 102.8, 105.0)], words)
    assert times[0]["start"] == 103.0


def test_a_lone_short_word_does_not_place_a_line(monkeypatch):
    neon_quotes(monkeypatch, (0, [(0, "I")], "", "know"))
    times, _ = match_lines([utt("I know", 1.0, 1.5)], [w("I", 1.0, 1.1), w("go", 1.2, 1.4)])
    assert times == [None]


def test_the_same_words_are_not_given_to_two_lines(monkeypatch):
    neon_quotes(monkeypatch, (0, [(0, "Yeah")], "", ""), (1, [(0, "Yeah")], "", ""))
    times, _ = match_lines([utt("Yeah.", 3.2, 3.5, "a"), utt("Yeah.", 3.7, 4.0, "b")], [w("Yeah", 3.74, 4.06)])
    assert sum(t is not None for t in times) == 1


def test_a_quote_said_twice_in_a_stretch_is_the_one_where_neon_placed_the_line(monkeypatch):
    neon_quotes(monkeypatch, (0, [(0, "Yeah")], "", ""))
    times, _ = match_lines([utt("Yeah.", 1.9, 2.1)], [w("Yeah", 1.0, 1.3), w("right", 1.4, 1.7), w("Yeah", 1.8, 2.1)])
    assert times[0]["start"] == 1.8


def test_a_quote_said_twice_in_a_stretch_goes_to_the_place_the_line_before_did_not_take(monkeypatch):
    # "二十歳" said by two people one after the other; Neon's times put both lines over the first
    neon_quotes(monkeypatch, (0, [(0, "Twenty")], "", ""), (1, [(0, "Twenty")], "", ""))
    times, _ = match_lines([utt("Twenty?", 0.9, 1.4, "a"), utt("Twenty.", 0.9, 1.5, "b")],
                           [w("Twenty", 1.0, 1.3), w("Twenty", 1.4, 1.7)])
    assert times[0]["start"] == 1.0 and times[1] is not None and times[1]["start"] == 1.4


def test_a_window_starts_early_enough_for_a_line_that_may_start_before_the_one_ahead_of_it():
    # the second line is another speaker's, which may start over the long line the first one follows
    todo = [(utt("Go on.", 10.0, 11.0, "a"), 10.0, 12.0), (utt("Wait!", 8.0, 9.0, "b"), 6.0, 13.0)]
    for a, b, ks in Lookup.windows(todo):
        assert all(a <= max(0.0, todo[k][1] - reconcile.CLIP_PAD) and todo[k][2] <= b for k in ks)


def test_a_quote_neon_wrote_a_little_differently_is_still_found():
    text, pos = written([w("Hello", 0, 1), w("there", 1, 2), w("my", 2, 3), w("friend", 3, 4)], [0, 1, 2, 3], L.get("en"))
    assert quoted(text, pos, "there my") == (1, 2) and quoted(text, pos, "there, my friend!") == (1, 3)
    assert quoted(text, pos, "goodbye") is None
    # in a long stretch, the letters of a quote are found here and there: it is where most of them are together
    said = ["Captain", "I", "need", "you", "all", "here", "now", "Jim", "to", "Shuttle", "37", "is", "my", "wife",
            "on", "board"]
    ws = [w(t, k, k + 1) for k, t in enumerate(said)]
    text, pos = written(ws, list(range(len(ws))), L.get("en"))
    assert quoted(text, pos, "Captain to Shuttle 37, is my wife on board?") == (8, 15)


def test_lines_parakeet_missed_are_asked_about_a_stretch_at_a_time_and_each_keeps_its_own_answer(monkeypatch,
                                                                                                tmp_path):
    lookup = Lookup(np.zeros(90 * SR, np.float32), L.get("ja"), tmp_path)
    going, most, asked, lock = [0], [0], [], threading.Lock()

    def ask(lines, a, b, words, name):
        with lock:
            going[0] += 1
            most[0] = max(most[0], going[0])
            asked.append((a, b, [u["text"] for u in lines]))
        time.sleep(0.2)
        with lock:
            going[0] -= 1
        return [{"heard": u["text"]} for u in lines]

    monkeypatch.setattr(lookup, "ask_window", ask)
    monkeypatch.setattr(lookup, "place", lambda u, res, a, lo, hi: {"start": lo, "end": hi, "text": res["heard"]})
    todo = [(utt(f"せりふ{k}", 2.0 + 8 * k, 3.0 + 8 * k), 1.5 + 8 * k, 3.5 + 8 * k) for k in range(8)]
    assert [x["text"] for x in lookup(todo)] == [f"せりふ{k}" for k in range(8)]
    assert all(b - a <= 30.0 for a, b, _ in asked) and len(asked) < len(todo)
    assert sorted(t for _, _, ts in asked for t in ts) == sorted(u["text"] for u, _, _ in todo)
    assert most[0] > 1


def match_exactly(lines, words, lang=None, near=None):
    """match_lines for lines Parakeet heard word for word."""
    lang = lang or L.get("en")
    keys, times, used = [norm(x["text"]) for x in words], [], set()
    for u in lines:
        want = split_words(u["text"], lang)
        j = next((j for j in range(len(words)) if keys[j:j + len(want)] == want), None)
        times.append(None if j is None else {"start": words[j]["start"], "end": words[j + len(want) - 1]["end"],
                                             "source": words[j]["source"]})
        used |= set() if j is None else set(range(j, j + len(want)))
    return times, used


class FakeLookup:
    lang = L.get("en")

    def __init__(self, answers, in_bed=None):
        self.answers, self.asked, self.in_bed = answers, [], in_bed or {}

    def __call__(self, todo, words=None):
        self.asked += todo
        return [self.answers.get(u["text"]) for u, _, _ in todo]

    def bed_words(self, spans):
        """Words heard in the music and effects: in_bed maps a start time to them."""
        return [self.in_bed.get(round(a, 1), []) for a, _ in spans]


def test_build_times_every_kind_of_line(monkeypatch):
    monkeypatch.setattr(reconcile, "match_lines", match_exactly)
    rng = np.random.default_rng(0)
    n = 20 * SR
    stem = np.zeros(n, np.float32)
    burst = lambda a, b, amp: (rng.standard_normal(int((b - a) * SR)) * amp).astype(np.float32)
    for a, b in [(0.5, 2.0), (13.1, 13.5), (16.0, 17.5)]:
        stem[int(a * SR):int(a * SR) + int((b - a) * SR)] = burst(a, b, 0.1)
    mix = stem + burst(0, 20, 0.001)
    mix[int(4.6 * SR):int(4.6 * SR) + int(1.4 * SR)] += burst(4.6, 6.0, 0.3)  # a voice only in music or effects

    listen = {"language": "English", "utterances": [
        utt("Hello there my friend", 1.0, 2.5), utt("We are out of time", 5.0, 6.5, "b"),
        utt("Ghost line here", 9.0, 10.0), utt("ため息", 13.0, 13.6, kind="nonverbal")]}
    stem_asr = {"segments": [{"start": 0.5, "end": 2.0, "text": "Hello there my friend"},
                             {"start": 16.0, "end": 17.5, "text": "Look out below"}],
                "words": [w("Hello", 0.5, 0.8), w("there", 0.8, 1.1), w("my", 1.1, 1.3), w("friend", 1.3, 2.0),
                          w("Look", 16.0, 16.4), w("out", 16.4, 16.8), w("below", 16.8, 17.5)]}
    lookup = FakeLookup({"We are out of time": {"start": 4.6, "end": 6.0, "source": "neon"}},
                        in_bed={16.0: ["look", "out"]})  # the shout also went into the effects
    res = build(listen, stem_asr, {"segments": [], "words": []}, stem, mix, lookup)

    segs = res["segments"]
    assert [(s["text"], s["source"]) for s in segs] == [
        ("Hello there my friend", "stem"), ("We are out of time", "neon"), ("Look out below", "asr")]
    assert (segs[0]["start"], segs[0]["end"]) == (0.5, 2.0)
    # the missing line is looked up after the line before it, around where Neon placed it
    (_, lo, hi), _ = lookup.asked
    assert 0.5 < lo <= 4.6 and 6.0 <= hi
    assert segs[1]["bed_voice"] and segs[1]["level_db"] is None
    assert not segs[0]["bed_voice"] and segs[0]["level_db"] is not None
    assert segs[2]["bed_voice"] and segs[2]["level_db"] is not None  # partly in the effects: its level is known
    assert [d["text"] for d in res["dropped"]] == ["Ghost line here"]
    (keep,) = res["nonverbal"]
    assert 12.9 < keep["start"] < 13.1 and 13.5 < keep["end"] < 13.7


def test_a_voice_split_between_stem_and_effects_is_told_from_steady_music(monkeypatch):
    monkeypatch.setattr(reconcile, "match_lines", match_exactly)
    rng = np.random.default_rng(1)
    n = 20 * SR
    noise = lambda sec, amp: (rng.standard_normal(int(sec * SR)) * amp).astype(np.float32)
    stem = np.zeros(n, np.float32)
    for a in (3, 13):
        stem[a * SR:(a + 2) * SR] = noise(2, 0.1)
    bed = noise(20, 0.001)
    bed[3 * SR:5 * SR] += noise(2, 0.08)        # the first line also went into the effects
    bed[10 * SR:17 * SR] += noise(7, 0.08)      # music as loud runs through the second line
    listen = {"utterances": [utt("First line here", 3.0, 5.0), utt("Second line here", 13.0, 15.0)]}
    words = [w(t, a + 0.5 * k, a + 0.5 * k + 0.4) for a in (3.0, 13.0)
             for k, t in enumerate(["First" if a == 3.0 else "Second", "line", "here"])]
    res = build(listen, {"segments": [], "words": words}, {"segments": [], "words": []}, stem, stem + bed,
                FakeLookup({}))
    assert [s["bed_voice"] for s in res["segments"]] == [True, False]


def test_a_span_running_past_the_end_of_the_audio_has_the_level_of_what_is_there():
    db = np.full(100, -20.0)
    assert loud_db(db, 100 * HOP - 0.2, 100 * HOP + 1.0) == -20.0
