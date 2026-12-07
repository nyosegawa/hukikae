import numpy as np

from hukikae.transcribe import cut_points, words_from_tokens


def tok(text, start, end):
    return {"text": text, "start": start, "end": end}


def test_sub_word_tokens_join_into_words_with_their_span():
    tokens = [tok(" Hel", 0.0, 0.2), tok("lo", 0.2, 0.4), tok(",", 0.4, 0.45), tok(" Thom", 0.6, 0.9),
              tok(".", 0.9, 0.95), tok(" I", 1.2, 1.3), tok("'m", 1.3, 1.4), tok(" here", 1.5, 1.8)]
    words = words_from_tokens(tokens)
    assert [w["text"] for w in words] == ["Hello,", "Thom.", "I'm", "here"]
    assert (words[0]["start"], words[0]["end"]) == (0.0, 0.45)
    assert (words[2]["start"], words[2]["end"]) == (1.2, 1.4)


def test_a_token_after_a_pause_starts_a_word_without_a_space():
    words = words_from_tokens([tok(" too.", 90.24, 90.48), tok("37", 103.54, 103.86), tok(" is", 104.02, 104.1)])
    assert [(w["text"], w["start"]) for w in words] == [("too.", 90.24), ("37", 103.54), ("is", 104.02)]


def test_a_number_said_right_after_a_word_is_a_word_of_its_own():
    words = words_from_tokens([tok(" over", 2.64, 3.0), tok("2", 3.1, 3.3), tok("50", 3.3, 3.76), tok(" took", 3.8, 4.0)])
    assert [x["text"] for x in words] == ["over", "250", "took"] and words[1]["start"] == 3.1


def test_punctuation_alone_is_not_a_word():
    words = words_from_tokens([tok(" -", 0.0, 0.1), tok(" Go", 0.2, 0.4), tok(" !", 0.4, 0.5)])
    assert [w["text"] for w in words] == ["Go!"]


def test_long_audio_is_cut_into_short_pieces_at_pauses():
    sr = 16000
    y = np.random.default_rng(0).standard_normal(40 * sr).astype(np.float32) * 0.1
    pauses = [(12.0, 12.2), (26.5, 26.7), (33.0, 33.2)]
    for a, b in pauses:
        y[int(a * sr):int(b * sr)] = 0
    cuts = cut_points(y, sr, max_sec=15.0)
    assert cuts[0] == 0 and cuts[-1] == len(y)
    assert all(b - a <= 15 * sr for a, b in zip(cuts, cuts[1:]))
    assert all(any(a <= c / sr <= b for a, b in pauses) for c in cuts[1:-1])
