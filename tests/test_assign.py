from hukikae.assign import cached, earlier_answers
from hukikae.util import write_json


def test_an_answer_is_kept_for_a_line_after_a_shot_before_it_is_split(tmp_path):
    """Splitting an earlier shot numbers the line's shot 1 as 2, and its people s1p3, s1p5 as s2p3, s2p5. Gemini is
    not asked again, and the answer names the speaker by the id they have now."""
    write_json(tmp_path / "l004_s001.json", {
        "line": 4, "shot": 1, "f0": 100, "f1": 140, "text": "Hi.", "picks": [106, 120, 133], "tag": "l004_s001",
        "labels": {"s1p3": "A", "s1p5": "B"}, "label": "B", "track": "s1p5", "mouth_visible": "yes"})
    span = {"line": 4, "shot": 2, "f0": 100, "f1": 140, "text": "Hi.", "picks": [106, 120, 133], "tag": "l004_s002",
            "labels": {"s2p3": "A", "s2p5": "B"}}
    got = cached(span, earlier_answers(tmp_path))
    assert got["track"] == "s2p5" and got["shot"] == 2 and got["tag"] == "l004_s002"
    someone_else = {**span, "labels": {"s2p3": "A", "s2p9": "B"}}
    assert cached(someone_else, earlier_answers(tmp_path)) is None


def test_a_clip_gemini_refuses_leaves_its_line_on_the_original_picture(tmp_path, monkeypatch):
    """Gemini refuses some pictures under its use policy, and always will; that line is not lip-synced, and the
    chapter's other lines are still asked about."""
    from hukikae import assign, gemini

    def refuse(*args, **kwargs):
        raise gemini.GeminiError('400 {"error":{"message":"Input blocked","code":"prohibited_content"}}')

    monkeypatch.setattr(assign, "ffmpeg", lambda *args: None)
    monkeypatch.setattr(gemini, "upload", lambda *args: None)
    monkeypatch.setattr(gemini, "media_part", lambda *args: None)
    monkeypatch.setattr(gemini, "ask_json", refuse)
    (tmp_path / "l002_s003.jpg").write_bytes(b"stills")
    span = {"line": 2, "shot": 3, "f0": 10, "f1": 40, "text": "Hi.", "picks": [14, 25, 35], "tag": "l002_s003",
            "labels": {"s3p1": "A"}}
    script = {"lines": [{}, {}, {"speaker_id": "mark", "transcript": "Hi."}], "characters": [],
              "source_language": "en"}
    got = assign.ask(tmp_path / "video.mp4", script, {"fps": 24.0}, span, tmp_path)
    assert got["track"] is None
    assert cached(span, earlier_answers(tmp_path))["track"] is None  # kept, so a rerun does not ask again


def test_gemini_is_told_the_time_of_the_line_in_the_clip_it_is_shown(tmp_path, monkeypatch):
    from hukikae import assign
    asked = []
    monkeypatch.setattr(assign, "ffmpeg", lambda *a: None)
    monkeypatch.setattr(assign.gemini, "upload", lambda *a: {})
    monkeypatch.setattr(assign.gemini, "media_part", lambda f: {})
    monkeypatch.setattr(assign.gemini, "ask_json", lambda parts, schema: asked.append(parts[-1]["text"]) or {
        "label": "A", "speaker_visible": True, "mouth_visible": "yes", "confidence": 1.0, "reason": ""})
    (tmp_path / "s.jpg").touch()
    script = {"characters": [{"speaker_id": "a", "name": "A", "gender": "male", "age_range": "", "personality": ""}],
              "lines": [{"speaker_id": "a", "transcript": "Hello."}]}
    span = {"line": 0, "f0": 240, "f1": 288, "tag": "s", "labels": {"p1": "A"}}  # 10 s to 12 s of the chapter
    assign.ask(tmp_path / "v.mp4", script, {"fps": 24.0}, span, tmp_path)
    assert "0.40〜2.40秒" in asked[0]
