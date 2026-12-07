![hukikae](docs/images/header.png)

[English](README.md) | 日本語

hukikae は動画をまるごと別の言語に吹き替えるツールです。元のセリフ1つ1つに合う吹替の台本を書き、登場人物ごとに声を配役し、新しいセリフを元の音楽と効果音に混ぜて、画面に映っている話し手の口の動きを作り直します。既定では日本語に吹き替えます。それも洋画の日本語吹替らしい少し大げさなノリです。

- **台本**: Gemini が動画を見て、元のセリフの長さとタイミングに合わせて各セリフを書きます。元の演技に合わせた演技の指示もつけます。
- **声**: 登場人物ごとに候補の声を元の俳優と聞き比べて Gemini TTS の声を選びます。人物と声は章をまたいで引き継ぐので、長い動画も吹き替えられます。
- **ミックス**: 吹替のセリフを元のセリフと同じ時刻と音量で置き換えます。音楽と効果音は残します。
- **リップシンク**: カメラの方を向いている話し手の口元を TBDub で作り直します。
- **スタジオ**: 吹替を始めて進み具合を見て、映像と見比べながら1行ずつ直せるブラウザのアプリです。スタジオでできる編集はすべてコマンドにもなっているので、同梱の Agent Skills を使えばエージェントにも同じことができます。

## デモ

[![hukikae で日本語吹替にした Tears of Steel](https://img.youtube.com/vi/7pD_xCHOnJA/maxresdefault.jpg)](https://www.youtube.com/watch?v=7pD_xCHOnJA)

Blender Foundation のオープンムービー [Tears of Steel](https://mango.blender.org/)(CC BY 3.0)を hukikae で日本語吹替にしたものです。各工程の仕組みは記事 [動画をまるごと吹き替えるhukikaeを作った話](https://nyosegawa.com/posts/hukikae/) にまとめています。

## はじめかた

macOS か Linux と Python 3.11 か 3.12、[uv](https://docs.astral.sh/uv/)、ffmpeg 6 以降が必要です。ほかに [speech.cpp](https://github.com/nyosegawa/speech.cpp/releases) のコマンドラインツール 0.11 以降を `speech` として PATH に置き、Gemini の API キーを `GEMINI_API_KEY` か `~/.config/gemini/api_key` に入れ、[Modal](https://modal.com) のアカウントを用意します。スタジオには Node.js 22.22 以降も必要です。

```
git clone https://github.com/nyosegawa/hukikae.git
cd hukikae
uv sync
uv run modal setup
uv run hukikae env                               # 足りないものを教えてくれる
```

コマンドラインで吹き替えるとき:

```
uv run hukikae dub film.mp4 work/film --remote              # 日本語に吹き替える
uv run hukikae dub anime.mp4 work/anime --to en --remote    # 英語に吹き替える
```

これで `work/film/output/dubbed.mp4`(吹替の音声)と `work/film/output/dubbed_lipsync.mp4`(吹替の音声とリップシンク)ができます。`--remote` をつけると分離と追跡も Modal で動くので、手元に GPU は要りません。リップシンクはいつも Modal で動きます。初回は Modal のイメージを作ってモデルの重みをダウンロードするので、一度だけ数分かかります。

スタジオを開いてそこから吹き替えることもできます。

```
uv run hukikae studio work                       # http://127.0.0.1:8765
```

## 費用と時間

Tears of Steel(12分、1920x800)を `--remote` で吹き替えたときの費用は、2026年12月の定価で約 $4.8 でした。

| 項目 | 費用 |
|---|---|
| Gemini: 話者の割り当て $1.51、台本 $0.75、聞き取り $0.64、時刻合わせ $0.30、配役 $0.18、TTS $0.05 | $3.43 |
| TBDub(H100) | 約 $1.1 |
| 分離(L40S)と追跡(T4) | 約 $0.3 |

ノートPCから動かして56分かかりました。そのうち10分は話者の割り当てで Gemini へのリクエストが1つ返ってこず、10分のタイムアウトを待っていた時間です。

## 使い方

### 吹き替える

```
uv run hukikae dub INPUT WORK_DIR [--from auto] [--to ja] [--remote] [--no-lipsync] [--chapter-sec 300]
                   [--yaw-max 60] [--gpus 4] [--until script|audio]
uv run hukikae resume WORK_DIR [--until script|audio]
uv run hukikae status WORK_DIR [--wait [SECONDS]]
uv run hukikae cost WORK_DIR
uv run hukikae review WORK_DIR
```

| オプション | 既定値 | 意味 |
|---|---|---|
| `--from` | auto | 元の言語のコード(`en`、`ja`、`fr` など)。`auto` ならセリフから判定します。 |
| `--to` | ja | 吹替の言語のコード。地域をつけるとその地域の声を使います(`en-GB`、`pt-PT`、`fr-CA`)。 |
| `--remote` | off | 分離と追跡を Modal(L40S と T4)で動かします。 |
| `--no-lipsync` | off | 吹替の音声ができたところで止めます。 |
| `--chapter-sec` | 300 | 章の長さの目安。これより短い動画は1章になります。 |
| `--yaw-max` | 60 | 顔の向きがこの角度を超える場面は元の映像のままにします。 |
| `--gpus` | 4 | TBDub に使う H100 のコンテナの数。 |
| `--until` | | 台本と配役のあと(`script`)か吹替の音声のあと(`audio`)で止めます。残りにお金をかける前に確認できます。 |

- `resume` は始めたときの入力とオプションで吹替を続け、足りないものと編集で古くなったものだけを作ります。
- `status` は各工程を済み、古い(編集で古くなった)、途中、未着手のどれかで表示します。`status --wait` は最大9分(または SECONDS 秒)そのディレクトリの吹替が終わるのを待ってから表示するので、バックグラウンドで吹替を始めたエージェントが終わりを待てます。
- 初回は Modal のイメージを作り、モデルの重みをボリューム `hukikae-steps` と `hukikae-tbdub` にダウンロードします。`HF_TOKEN` を設定すると、Hugging Face から自分のトークンでダウンロードします。
- `cost` は `WORK_DIR/logs/gemini_usage.jsonl` から Gemini のトークン数と定価での費用を合計します。
- `review` は章ごとに Gemini に元の動画と吹替を見せて、視聴者が気づきそうな点(元の言語が聞こえる、吹き替えていないセリフ、タイミング、音量や勢いの急な変化)を時刻つきで `WORK_DIR/review/` に書き出します。5分の章1つで約 $0.5 かかります。測定ではなく、確かめるための参考意見です。

### スタジオ

`uv run hukikae studio [ROOT] [--port 8765] [--no-open]` はこのコンピュータの中だけでスタジオを動かし、ブラウザで開きます。ROOT は作業ディレクトリをまとめたフォルダ(既定は `work`)か、作業ディレクトリ1つです。表示は英語と日本語、ライトとダークに対応しています。

- **プロジェクト**: ROOT にある吹替とその進み具合。動画ファイルからオプションを決めて新しい吹替を始められます。最後まで通すか、台本か吹替の音声までで止めるかを選べます。
- **進行状況**: 全部の章の全部の工程、実行のログ、ここまでの費用、続きを動かすボタンと止めるボタン。
- **確認と修正**: 映像と原音と吹替の波形、セリフを1つのタイムラインに並べ、カットの位置も示します。各セリフには見つかった問題(読み間違い、速めすぎ、カットをまたいでいる、大きすぎる、小さすぎる、レビューの指摘)が出ます。セリフを原音と吹替で再生して聞き比べ、書き直し(読みと長さは入力しながら数え直します)、Gemini に言い換えを3つ出してもらい、演技の指示を変え、TTS に読み方を教え、ドラッグで動かしたり時間を変えたりできます。元の声のまま残したり、吹替で抜けたセリフを足したり、確認済みにしたりもできます。「音声に反映」は変わったところのテイクとミックスを作り直し、「リップシンクまで反映」はセリフが変わったショットのリップシンクも作り直します。画面全体をキーボードで操作できます(`?` で一覧)。
- **配役**: 登場人物ごとの声、名前、人物像、基本の演技の指示。声を比べるためのサンプルもあります。
- **リップシンク**: リップシンクのジョブとその結果。ショットを元の映像のままにしたり、失敗したジョブをやり直したりできます。
- **書き出し**: 吹替の動画、ミックス、吹替の字幕(SRT)。
- **設定**: このコンピュータに揃っているものと足りないもの(`hukikae env`)、Gemini の API キー。

### コマンドラインで確認して直す

スタジオの編集はスクリプトやエージェントのためにコマンドにもなっています。セリフは章と番号で呼びます(`c01-034`)。

```
uv run hukikae lines WORK_DIR [--check] [--speaker ID] [--chapter N] [--json]   # --check: まだ確認が要るもの
uv run hukikae edit WORK_DIR LINE [--dub TEXT] [--reading KANA] [--say KANA] [--style TEXT] [--speaker ID]
                                  [--start SEC] [--end SEC] [--mode dub|original|mute] [--retake]
uv run hukikae suggest WORK_DIR LINE [--fit] [--hint TEXT]       # Gemini の言い換え3つ
uv run hukikae add WORK_DIR --start SEC --end SEC --speaker ID --transcript TEXT --dub TEXT
uv run hukikae character WORK_DIR SPEAKER [--voice NAME] [--name TEXT] [--persona TEXT] [--base-style TEXT]
uv run hukikae voices WORK_DIR
uv run hukikae lipsync WORK_DIR JOB_ID --off|--on|--retry
uv run hukikae check WORK_DIR LINE... [--undo]
uv run hukikae resume WORK_DIR --until audio                     # 変わったところのテイクとミックスを作り直す
```

編集で変わるのは台本と `cast.json` だけです。影響するものは `resume` が作り直します。ディレクトリの吹替が動いているあいだは編集できません。

### Agent Skills

`.agents/skills/` には2つの [Agent Skills](https://agentskills.io) があり、Claude Code 向けに `.claude/skills/` へリンクしています。Codex は `.agents/skills/` を直接読みます。

- `hukikae-dub`: 吹替を作ります。台本のあとと音声のあとで止めて確認し、最後まで仕上げます。
- `hukikae-review`: まだ確認が要るセリフを順に見て、間違いを直し、音声を作り直し、済んだものを確認済みにします。`scripts/worklist.py` は `hukikae lines --json` を間違っていそうな順の短い一覧にします。

### 言語

使える言語はモデルで決まります。元の言語には時刻つきの単語が、吹替の言語には Gemini TTS の声が必要です。言語ごとの設定(モデル、単語の対応の取り方、セリフの長さを数える単位、話してよい速さ)は `hukikae/lang.py` にあります。

| 元の言語として | 言語 |
|---|---|
| Parakeet で単語の時刻を取る | 英語、日本語、ブルガリア語、クロアチア語、チェコ語、デンマーク語、オランダ語、エストニア語、フィンランド語、フランス語、ドイツ語、ギリシャ語、ハンガリー語、イタリア語、ラトビア語、リトアニア語、マルタ語、ポーランド語、ポルトガル語、ルーマニア語、ロシア語、スロバキア語、スロベニア語、スペイン語、スウェーデン語、ウクライナ語 |
| Qwen3-ForcedAligner で単語の時刻を取る | 中国語、広東語、韓国語 |
| 発話区間に単語を均等に割り振るのでセリフの時刻は粗い | アラビア語、フィリピン語、ヒンディー語、インドネシア語、マケドニア語、マレー語、ペルシャ語、タイ語、トルコ語、ベトナム語 |

| 吹替の言語として(Gemini TTS の声、2026年12月) | 言語 |
|---|---|
| 40以上 | 英語、日本語、韓国語、ヒンディー語、ポルトガル語、アラビア語、ドイツ語、フランス語、ポーランド語、イタリア語、ギリシャ語、ベトナム語 |
| それより少ない | オランダ語(33)、スペイン語(22、スペイン)、チェコ語(14)、インドネシア語(6) |
| 2つなので人物どうしで声を共有する | 中国語、広東語、ロシア語、トルコ語、タイ語、ウクライナ語、ルーマニア語、ペルシャ語、フィリピン語、マレー語 |

最後まで確認したのは英語から日本語だけです。ほかの組み合わせも最後まで動きますが、セリフの長さと話す速さは推定値で、ネイティブの耳ではまだ誰も聞いていません。

### 手元で分離する

`--remote` をつけないと分離は手元(Apple Silicon か CUDA)で動きます。Bandit は torchaudio 2.5 が必要なので、専用の環境を作ります。

```
git clone https://github.com/kwatcharasupat/bandit-v2.git ~/src/bandit-v2
git -C ~/src/bandit-v2 checkout d5563d9031e95fdaa3e5a73d5020b9a0df61adb6
uv venv .venv-bandit --python 3.11
uv pip install --python .venv-bandit torch==2.5.1 torchaudio==2.5.1 pytorch-lightning==2.6.6 librosa==0.11.0 \
  numpy soundfile omegaconf tqdm
curl -L -o models/checkpoint-multi.ckpt --create-dirs \
  "https://zenodo.org/records/12701995/files/checkpoint-multi.ckpt?download=1"
export HUKIKAE_BANDIT_PYTHON=$PWD/.venv-bandit/bin/python HUKIKAE_BANDIT_REPO=~/src/bandit-v2 \
  HUKIKAE_BANDIT_CKPT=$PWD/models/checkpoint-multi.ckpt
```

`--remote` のときに `--bandit-ckpt` を渡すと、Zenodo から取ってくる代わりにそのチェックポイントをアップロードします。Zenodo からのダウンロードは遅いです。

## 仕組み

吹替は次の工程を順に通ります。どの工程も出力をアトミックに書き、出力があればスキップするので、同じコマンドをもう一度動かすと止まったところから再開します。各工程は `python -m hukikae.<module> --help` で単独でも動かせます。

| 工程 | モジュール | やること |
|---|---|---|
| 分離 | `separate` | Bandit v2(DnR v3 multi)が音声を台詞と音楽と効果音に分けます。長い入力は前後8秒の文脈をつけた60秒ずつで処理し、一度に処理したときと同じ結果になります。 |
| 音楽と効果音の中の声 | `bedvox` | Demucs(htdemucs)が音楽と効果音から声を取り出します。叫びや無線の声、大きな音楽の下の声のように Bandit がそちらに入れてしまった声です。ミックスでは吹替のセリフの下から抜き、時刻合わせでも手がかりに使います。`--remote` では分離の直後に同じジョブの中で Modal で動きます。それ以外では CUDA か CPU で動きます。Apple の MPS では Demucs が声の代わりに大きなクリック音を返したので使いません(Apple Silicon の CPU で10分の音声が2分ほどです)。 |
| 言語 | `transcribe --detect` | `--from` で指定しなければ、Qwen3-ASR がいちばん長いセリフの区間から元の言語を判定します。 |
| 書き起こし | `transcribe` | Parakeet(speech.cpp で動かす)が台詞の音声と元の音声を単語ごとに書き起こします。Silero VAD が発話とした区間ごとに処理し、英語とヨーロッパの24言語は Parakeet TDT 0.6B v3、日本語は日本語のモデルを使います。ほかの言語は Qwen3-ASR で書き起こし、Qwen3-ForcedAligner で単語の時刻を取ります。音楽と効果音から取り出した声は VAD が叫びや無線の声をほとんど拾わないので、代わりに間で区切って最大15秒ずつにします。 |
| 章 | `chapters` | 約 `--chapter-sec` 秒ずつの章に分けます。前後0.6秒に声のないショットの切れ目で切り、なければ間の真ん中で切ります。 |
| 聞き取り | `listen` | Gemini が章ごとに動画を見て、すべての声を順に挙げます。セリフ、無線や画面外の声、音楽に埋もれた声、言葉でない声(ため息、うめき声、叫び)まで含みます。 |
| 時刻合わせ | `reconcile` | 言葉は Gemini の一覧から取り、時刻は音声から取ります。Gemini は自分が挙げたセリフと Parakeet の書き起こし(台詞の音声、音楽と効果音の中の声、元の音声)を並べて読み、表記が違っても(漢字とかな、聞き間違えた名前)各セリフに当たる部分を書き起こしから引用します。セリフはその単語の時刻を使います。Parakeet が拾えなかったセリフ(多くは別の声に重なった短い返事)は30秒ずつ音声を聞かせ直し、Parakeet の単語と時刻を手がかりにどこで言っているかを Gemini が答えます。それを Qwen3-ForcedAligner で詰めてそこにある声に合わせます。誰も聞き取れなかったセリフは捨てます。Parakeet が聞いたのに Gemini が挙げなかったセリフは足します。各セリフには元の音量と、その声が音楽や効果音の側に入ったかどうかを記録します。 |
| 台本 | `script` | Gemini が動画を見て、登場人物、場面の響き、吹替のセリフ(セリフごとのモーラ数、音節数、文字数の上限の中で)、元の音量に合わせた演技の指示を書きます。日本語は洋画の日本語吹替の言い回しで書き、ほかの言語はその言語の吹替でよく使われる書き方にします。後の章にはそれまでのあらすじと既に出た登場人物を渡します。 |
| 配役 | `cast` | 人物ごとに候補の声を3つ選んで同じセリフを読ませ、Gemini が元の声と比べて1つを選びます。ほかの人物がすでに使っている声は除くので、2人の人物が同じ声になることはありません。 |
| TTS | `synth` | Gemini Flash TTS が全部のセリフを読みます。長すぎるセリフは速く読み直し、それでも長ければ Gemini が短く言い換え、最後に音程を変えずに速め、いちばん短いテイクを使います。Qwen3-ASR が読んだ音声を台本と比べ、読み間違えたセリフは読み直して、正しく読めているほうのテイクを使います。元のセリフより大きすぎたり小さすぎたりするテイク(同じ話者の中で比べる)は、抑えるか張るように指示をつけて読み直します。 |
| ミックス | `mix` | セリフを元の時刻に置いて音楽と効果音に混ぜ、場面に合うリバーブをかけ、元の話者の音量に合わせます。各セリフは元の音量に従いますが、同じ話者の前後30秒のセリフの中央値から6dB以内に収めます。元の音量が測れないセリフはその中央値にします。音楽と効果音の中から取り出した声は、元のセリフの周りで、そのセリフに重なる声の終わりまで抜きます。元の声が音楽や効果音の側にある場面では、音楽と効果音を吹替のセリフの6dB下まで下げます(最大12dB)。言葉でない声は台詞の音声から戻します。ミックス全体は元の動画のラウドネスに合わせ、-1dBFS でリミッターをかけます。 |
| 追跡 | `track` | D-FINE が人を見つけ、ByteTrack がショットの中で追いかけ、MediaPipe が顔のランドマークと向きを取ります。 |
| 話者の割り当て | `assign` | Gemini が人物にラベルを付けたクリップと静止画を見て、各セリフを誰が話しているかを答えます。 |
| リップシンクのジョブ | `lipsync` | 顔の向きが `--yaw-max` 度より小さい映っている話し手ごとに、顔の切り出し(512x512、25fps)とその人の音声を作ります。追跡がどの ID を付けても、1つのジョブは1つの顔を追いかけます。 |
| リップシンク | `remote/tbdub` | TBDub Student(2ステップ)を Modal の H100 で動かし、ジョブを複数のコンテナに分けます。TBDub には、遠距離用の顔検出器が顔を見つけられないときに MediaPipe の近距離用の顔検出器に聞き直すパッチを当てています。遠距離用の検出器は切り出しと同じくらい大きな顔でも見落とすことがありました。それでも TBDub が処理できないジョブは元の映像のままにします。 |
| 貼り戻し | `paste` | 切り出した映像を、顔のまわりのぼかした楕円の中で元のフレームに戻します。 |

セリフや人物を変えたとき(スタジオでも、[コマンドラインで確認して直す](#コマンドラインで確認して直す)のコマンドでも)、`hukikae resume` はそれに関係するものだけを作り直します。TTS、ミックス、リップシンクのジョブ、貼り戻しは入力が変わったときだけ動くので、配役を変えるとその人物のセリフとリップシンクのジョブだけが作り直されます。

### 作業ディレクトリ

```
WORK_DIR/
  source/        入力の音声(48 kHz)と、必要なら正規化した動画
  languages.json 元の言語と吹替の言語
  stems/         speech.wav, music.wav, sfx.wav, bed_vocals.wav(音楽と効果音の中の声)
  asr.json       台詞の音声の書き起こし。asr_bed.json は bed_vocals.wav、asr_mix.json は元の音声の書き起こし
  chapters.json  章の分け方
  keep_all.json  ミックスで残す台詞の音声の区間(言葉でない声)
  chapters/cNN/  章ごと: listen.json, segments.json, script.json, casting/, dub/(TTS のセリフ),
                 vision/(追跡と割り当て), lipsync/
  cast.json      章をまたいだ登場人物と声
  logs/          工程ごとのログ、gemini_usage.jsonl
  output/        dub_mix.wav, dubbed.mp4, dubbed_lipsync.mp4
```

フレームレートが可変の入力、回転のメタデータがある入力、縦横が奇数の入力は、最初に一度だけエンコードし直します。フレームの番号をすべての工程で共有するためです。

## 開発

```
uv run --group dev pytest
uv run hukikae studio work --no-open
cd studio && npm install && npm run dev          # http://127.0.0.1:5173、/api はサーバーに送る
```

## ライセンス

hukikae は MIT License で公開しています。hukikae が動かすモデルとコードにはそれぞれのライセンスがあります。

| コンポーネント | ライセンス |
|---|---|
| [Bandit v2](https://github.com/kwatcharasupat/bandit-v2) のコード | Apache-2.0 |
| [Bandit v2 のチェックポイント](https://zenodo.org/records/12701995) | CC BY-SA 4.0 |
| [Demucs](https://github.com/adefossez/demucs) のコードと htdemucs の重み | MIT(重みはコードと一緒に公開されています。Hugging Face のコピーにはライセンスの記載がありません) |
| [Parakeet TDT 0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3)、[Parakeet TDT-CTC 0.6B ja](https://huggingface.co/nvidia/parakeet-tdt_ctc-0.6b-ja) | CC BY 4.0 |
| [Qwen3-ASR 1.7B と 0.6B](https://huggingface.co/Qwen/Qwen3-ASR-1.7B) | Apache-2.0 |
| [Qwen3-ForcedAligner 0.6B](https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B-hf)、[Silero VAD](https://github.com/snakers4/silero-vad) | Apache-2.0、MIT |
| [D-FINE small (COCO)](https://huggingface.co/ustc-community/dfine-small-coco) | Apache-2.0 |
| [trackers](https://github.com/roboflow/trackers)(ByteTrack)、[supervision](https://github.com/roboflow/supervision) | Apache-2.0、MIT |
| [MediaPipe](https://github.com/google-ai-edge/mediapipe) とその face landmarker | Apache-2.0 |
| [PySceneDetect](https://github.com/Breakthrough/PySceneDetect) | BSD-3-Clause |
| [TBDub](https://github.com/TaoLiveAIGC/TBDub) のコードと重み(コードには `remote/tbdub_near_faces.patch` を当てています) | Apache-2.0 |
| [X-Dub](https://huggingface.co/KlingTeam/X-Dub) の Wan2.2 VAE、[HuBERT large](https://huggingface.co/facebook/hubert-large-ll60k) | Apache-2.0 |

スタジオのサーバーは [FastAPI](https://github.com/fastapi/fastapi)(MIT)、[Uvicorn](https://github.com/encode/uvicorn) と Starlette(BSD-3-Clause)、python-multipart(Apache-2.0)で動いています。ブラウザのアプリは React、React Router、TanStack Query、Radix UI、shadcn/ui、Tailwind CSS、lucide、sonner(MIT か ISC)を使い、フォントは [M PLUS Rounded 1c](https://github.com/coz-m/MPLUS_FONTS)(SIL Open Font License 1.1)です。ビルドには Lightning CSS(MPL-2.0)と caniuse-lite(CC BY 4.0)を使いますが、どちらもビルドしたアプリには入りません。

Demucs は MP3 を書くために lameenc(LGPL-3.0)をインストールしますが、hukikae はそれを使いません。Gemini と Modal はそれぞれの規約に従う有料のサービスです。吹き替えてよいのは使う権利を持っている動画だけです。
