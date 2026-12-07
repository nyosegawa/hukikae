"""Have Gemini Neon list every voice in a chapter: lines, radio and off-screen voices, shouts and sighs.

Parakeet misses lines (short ones in long stretches, and lines that separation put into the music or effects
stem); Neon hears them but its times run up to a second or two off. reconcile.py takes the words from Neon and
the times from the audio.

    python -m hukikae.listen <video.mp4> <out.json>
Output: {"language": "English", "utterances": [{"start", "end", "speaker", "text", "kind"}]}
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import gemini
from .util import write_json

_str = {"type": "string"}
SCHEMA = {
    "type": "object",
    "properties": {
        "language": _str,
        "utterances": {"type": "array", "items": {
            "type": "object",
            "properties": {"start": {"type": "number"}, "end": {"type": "number"}, "speaker": _str, "text": _str,
                           "kind": {"type": "string", "enum": ["speech", "nonverbal"]}},
            "required": ["start", "end", "speaker", "text", "kind"]}},
    },
    "required": ["language", "utterances"],
}
PROMPT = """添付の動画の音声を最後まで聞き、聞こえる人の声を出てくる順にすべて書き出してください。吹替版を作るための書き起こしです。

- 画面に映っている人のセリフのほか、無線や放送の声、画面の外の声、遠くの叫び声、音楽や効果音に埋もれた声、ほかの人と重なった声も、1つずつ書きます。
- 1つの項目は1文までにします。間を置いて続くセリフは、別の項目に分けます。
- text は話された言語のまま、聞こえたとおりに書きます。
- ため息、うめき声、息づかい、笑い声、言葉のない叫び声は kind を nonverbal にし、text には何の声かを日本語で短く書きます。
  言葉を含む叫び(「Go!」「No!」など)は speech です。
- start と end は動画の先頭からの秒数で、声が実際に始まる時刻と終わる時刻を、0.1秒の単位でできるだけ正確に書きます。
- speaker は、人物を区別できる短い英語の名前にします(captain, old_thom, radio など)。同じ人物にはいつも同じ名前を使います。
- language には、話されている言語の英語名を書きます(English など)。
"""


def listen(video: Path) -> dict:
    file = gemini.upload(video, "video/mp4")
    res = gemini.ask_json([gemini.media_part(file), {"type": "text", "text": PROMPT}], SCHEMA, thinking="high")
    res["utterances"] = sorted((u for u in res["utterances"] if u["end"] > u["start"] >= 0),
                               key=lambda u: u["start"])
    return res


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("video", type=Path)
    ap.add_argument("out", type=Path)
    args = ap.parse_args(argv)
    res = listen(args.video)
    write_json(args.out, res)
    for u in res["utterances"]:
        print(f"{u['start']:7.2f}-{u['end']:7.2f} [{u['kind']}] {u['speaker']}: {u['text']}", file=sys.stdout)


if __name__ == "__main__":
    main()
