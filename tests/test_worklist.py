import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".agents/skills/hukikae-review/scripts/worklist.py"
spec = importlib.util.spec_from_file_location("worklist", SCRIPT)
worklist = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worklist)


def test_a_review_note_near_no_line_is_on_the_worklist():
    data = {"lines": [], "review": [
        {"time": 61.0, "kind": "missing", "detail": "台詞がない", "severity": 3, "chapter": 0},
        {"time": 70.0, "kind": "other", "detail": "細かい点", "severity": 1, "chapter": 0},
        {"time": 80.0, "kind": "timing", "detail": "遅い", "severity": 3, "chapter": 0, "line": "c00-001"}]}
    rows = worklist.worklist(data, None, everything=False)
    assert [(r["id"], r["time"], r["levels"]) for r in rows] == [(None, "1:01.0", ["warn"])]
