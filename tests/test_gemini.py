import http.client
import json

from hukikae import gemini


class Answer:
    def __init__(self, body: bytes | Exception):
        self.body = body

    def read(self):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


def answering(monkeypatch, *bodies):
    queue = list(bodies)
    monkeypatch.setattr(gemini, "_request", lambda *a, **k: Answer(queue.pop(0)))
    monkeypatch.setattr(gemini.time, "sleep", lambda _s: None)


def test_an_answer_cut_off_while_it_is_read_is_asked_for_again(tmp_path, monkeypatch):
    voices = {"voices": [{"id": "Kore"}]}
    answering(monkeypatch, http.client.IncompleteRead(b'{"voi'), json.dumps(voices).encode())
    assert gemini.voices("ja-JP", tmp_path / "voices.json") == [{"id": "Kore"}]


def test_an_empty_list_of_voices_is_not_kept_for_the_next_run(tmp_path, monkeypatch):
    answering(monkeypatch, b'{"voices": []}')
    assert gemini.voices("ja-JP", tmp_path / "voices.json") == []
    assert not (tmp_path / "voices.json").exists()


def test_tts_costs_what_it_cost_on_the_day_it_was_used(tmp_path):
    import json

    from hukikae import gemini
    log = tmp_path / "usage.jsonl"
    rec = lambda day: json.dumps({"time": f"{day}T12:00:00", "model": gemini.TTS,
                                  "usage": {"total_input_tokens": 0, "total_output_tokens": 1_000_000}})
    log.write_text(rec("2026-12-31") + "\n" + rec("2027-01-01") + "\n")
    assert gemini.usage_cost(log)[gemini.TTS]["usd"] == 9.0 + 18.0
