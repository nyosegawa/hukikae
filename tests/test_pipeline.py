import pytest

from hukikae import pipeline
from hukikae.pipeline import Options, Pipeline, sync_voices


def test_cast_json_decides_the_voices_of_every_chapter():
    cast = [{"speaker_id": "tom", "voice": "v9", "casting_reason": "changed by hand"},
            {"speaker_id": "scientist"},  # voice deleted to cast again
            {"speaker_id": "celia", "voice": "v2"}]
    script = {"characters": [{"speaker_id": "tom", "voice": "v1", "casting_reason": "first pick"},
                             {"speaker_id": "scientist", "voice": "v1", "casting_reason": "first pick"},
                             {"speaker_id": "celia", "voice": "v2"},
                             {"speaker_id": "newcomer", "voice": "v5"}]}
    assert sync_voices(script, cast)
    chars = {c["speaker_id"]: c for c in script["characters"]}
    assert chars["tom"]["voice"] == "v9" and chars["tom"]["casting_reason"] == "changed by hand"
    assert "voice" not in chars["scientist"] and "casting_reason" not in chars["scientist"]
    assert chars["newcomer"]["voice"] == "v5"
    assert not sync_voices(script, cast)


def test_a_run_stopped_while_it_waits_on_modal_stops_the_modal_app(tmp_path, monkeypatch):
    stopped = []

    def interrupted(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(pipeline, "run", interrupted)
    monkeypatch.setattr(pipeline, "stop_modal_app", lambda log, env: stopped.append(log))
    p = Pipeline(tmp_path / "in.mp4", tmp_path / "wd", Options())
    with pytest.raises(KeyboardInterrupt):
        p.modal("tbdub", [], tmp_path / "wd/logs/tbdub.log")
    assert stopped == [tmp_path / "wd/logs/tbdub.log"]
