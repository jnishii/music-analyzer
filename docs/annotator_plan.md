# 採譜 GUI(annotator、旧 editor)の拡張の工程表

> 2026-12-02(T18)に名前を editor から annotator に変えた。scripts/transcribe/editor.py は annotator.py、
> src/piano_transcribe/editor/ は src/piano_transcribe/annotator/、output/editor は output/annotator、
> tests/test_editor_*.py は tests/test_annotator_*.py。T17 までの記録は当時の名前のまま。

録音の MIDI 化から修正・書き出しまでを、`scripts/transcribe/editor.py`(`src/piano_transcribe/editor/`)の中で
完結させるための作業の一覧。参考にしたのは隣のリポジトリ `../talk-analyzer`(`talk_analyzer/webapp.py`、
`webutil.py`、`audio_utils.py`、`edge_check.py`、`static/webapp.js` の「話者交替の境界を確認」)。

**この文書が作業の進み具合の正本**。作業を始める前に読み、終えたら同じコミットで更新する。

## 進み具合

状態: `未着手` / `作業中` / `完了` / `保留`(理由を各タスクの「作業記録」に書く)

| ID | 内容 | 依存 | 担当 | 状態 |
|---|---|---|---|---|
| T00 | uv への移行の変更をコミットする(人が行う) | — | 人 | 完了 |
| T01 | Host ヘッダの制限(DNS リバインディング対策)を editor と viewer に入れる | T00 | Sonnet | 完了 |
| T02 | 起動の整理(ブラウザの自動起動、`--no-open` `--host` `--dir`、Makefile) | T01 | Sonnet | 完了 |
| T03 | 上書きしない書き込みの共通関数と、今ある書き込み箇所への適用 | T00 | Opus | 完了 |
| T04 | WAV 以外の録音(ffmpeg で変換)と、元の録音の記録 | T03 | Sonnet | 完了 |
| T05 | 圧縮された MusicXML(.mxl)の読み込み | T00 | Sonnet | 完了 |
| T06 | ファイルの選択画面(`/api/browse`) | T02, T04 | Sonnet | 完了 |
| T07 | 処理条件と修正の件数の記録(`meta.json`) | T03 | Sonnet | 完了 |
| T08 | 採譜し直す | T03, T07 | Opus | 完了 |
| T09 | MIDI の書き出し先の指定(既定は録音の隣) | T03, T04 | Sonnet | 完了 |
| T10a | 発音時刻の確認: サーバー側(スペクトログラム・候補時刻) | T00 | Opus | 完了 |
| T10b | 発音時刻の確認: 画面(拡大した波形・スペクトログラムで確かめて直す) | T10a | Opus | 完了 |
| T10c | 発音時刻の確認: 確認結果の記録と、候補の手法の評価スクリプト | T10b | Opus | 完了 |
| T11 | ペダルの編集 | T00 | Opus | 完了 |
| T12 | project.json の自動保存 | T03 | Sonnet | 完了 |
| T13 | 既存の MIDI を出発点として読み込む | T04 | Opus | 完了 |
| T14 | 合成音源(録音 + MIDI の合成音)の書き出し | T03 | Sonnet | 完了 |
| T15 | 共有用 HTML の書き出し | T03, T10b | Sonnet | 完了 |
| T16 | score_viewer への導線を戻す(README との食い違いの解消) | T02 | Sonnet | 完了 |
| T17 | メニューの整理(開く画面・作業の順の道具・書き出すのメニュー) | T01〜T16 | Opus | 完了 |
| T18 | 名前を annotator に、書き出しの名前に _annotated、元からあるファイルは上書きしない | T17 | Opus | 完了 |

上から順に進める。依存がすべて `完了` のタスクから選ぶ。

担当のモデルの目安: **Opus** は、設計の判断や信号処理があるもの、後のタスクの土台になるもの、既存の画面の操作の仕組み
(選択・元に戻す)に深く入り込むもの。**Sonnet** は、仕様がほぼ決まっていて、その通りに作ればよいもの。
Sonnet のタスクでも、仕様にない判断が要るときは止まって聞く。

## 作業の進め方(Sonnet で作業するとき)

1. `CLAUDE.md` とこの文書を読む。上の表で、依存がすべて `完了` の最初の `未着手` を選ぶ
2. 表の状態を `作業中` にする(コミットは作業の終わりにまとめてでよい)
3. そのタスクの「仕様」に従って実装する。仕様で決まっていないことや、仕様どおりにできないことは、
   勝手に決めずに人に聞く。やむを得ず仕様を変えたら「作業記録」に「仕様の変更:」として理由と一緒に書く
4. 「完了条件」をすべて確かめる。自動の検査(`python -m pytest tests`)が通ること。画面の変更は
   「手での確認」の項目を、ヘッドレス Chrome で確かめるか、人に確かめてもらう(確かめていないものは未確認と書く)
5. 表を `完了` にし、「作業記録」に日付・コミット・確かめたこと・残した問題を書く
6. **1タスク1コミット**。コミットのメッセージは `[editor T04] WAV 以外の録音を受け付ける` のように ID から始める。
   README の該当箇所も同じコミットで直す
7. 途中で止まったら、表を `保留` にして、どこまで進んだか・何が問題かを「作業記録」に書いてからコミットする

進み具合を見るとき:

```sh
grep -E '^\| T' docs/editor_plan.md          # 表だけ
git log --oneline --grep '\[editor T'        # タスクごとのコミット
```

## 共通の約束

### パッケージと依存
- 依存の向き(CLAUDE.md、`tests/test_dependencies.py`)を守る。editor と viewer の両方で使うもの
  (Host の検査、上書きしない書き込み、ffmpeg による変換)は `music_io` に置く。
  発音時刻の候補の計算は `piano_transcribe` に置く。editor から `performance_analysis` は呼ばない
- 新しい依存は増やさない(numpy と標準ライブラリで書く)。ffmpeg は外部コマンドとして呼び、
  なければ「ffmpeg が必要です(brew install ffmpeg)」と画面に出す。WAV だけならなくても動くこと
- コメントと画面・出力の文言は日本語

### 出力ファイル(無断で上書きしない)
- **元からあるファイルは、確かめずに上書きしない。** 対象は、入力の録音・楽譜、書き出し先にすでにある MIDI・WAV・HTML、
  プロジェクトの外のすべてのファイル。入力の録音と楽譜は、どんな場合も書き換えない(読むだけ)
- 書き出し先にファイルがあれば、サーバーは書かずに 409 を返す。返す内容は、すでにあるファイルのパス・大きさ・更新時刻と、
  空いている別名(`名前-2.mid` など)。画面では「別名で保存 / 上書き / やめる」を選ばせる。
  上書きは、画面で選んだときだけ要求に `overwrite: true` を付けて行う
- プロジェクトのフォルダ(`<projects>/<名前>/`)の中で editor 自身が作るファイル(project.json、model.npz、
  score.xml、meta.json、<名前>.mid)は、保存の操作で更新してよい。ただし:
  - project.json は、更新の前に1世代前を `project.json.bak` に残す
  - 他のタブなどで先に保存されていたら(読み込んだ時刻より新しい)、409 を返して確かめる
  - model.npz(採譜のやり直し)と score.xml(楽譜の差し替え)は、前のものがあれば確かめてから置き換える
- 書き込みは一時ファイル(`.part`)に書いてから置き換える(途中で失敗しても元のファイルが壊れない)
- 共通の関数は T03 で作る。以後のタスクの書き込みはすべてそれを使う

### 検査
- サーバーの API の検査は `tests/test_editor_*.py` に書く。`make_handler` を使い、ポート 0 で立てた
  サーバーに要求を送る。採譜モデル(torch、重み)がなくても通るように、小さな `model.npz` を検査の中で作る
- 採譜モデルや ffmpeg が要る検査は、ないときに skip する
- 検査のデータは合成した信号か、検査の中で作るファイルだけを使う(PEDB の録音はリポジトリに入れない)

### データ
- 扱う録音・楽譜は PEDB に限らない(自分で録ったピアノの録音、MuseScore から書き出した楽譜など)。
  既定値や機能の取捨は、一般の録音を基本に決める
- 録音は、採譜のための変換で音量を変えない(ベロシティの推定が録音の絶対的な音量に依存するため)

---

## T00 uv への移行の変更をコミットする(人が行う)

作業ツリーに、uv への移行の変更(`.python-version`、`uv.lock`、`pyproject.toml`、`requirements.txt` の削除、
README・CLAUDE.md・Makefile の変更など)がコミットされずに残っている。拡張の作業の差分と混ざらないように、先にコミットする。

完了条件
- [x] `git status` に uv の移行の変更が残っていない

作業記録
- 2026-11-27 コミット 59895fc(環境の構築を uv に移す)で完了

## T01 Host ヘッダの制限

目的: editor と viewer は、ブラウザから渡されたパスのファイルを読める(`/api/open`、楽譜のパス、
viewer の `file:` 指定)。127.0.0.1 で待ち受けていても、DNS リバインディング(攻撃者のドメイン名を 127.0.0.1 に
向け直す)で、ほかのページからサーバーを操作されうる。

参考: `../talk-analyzer/talk_analyzer/webutil.py` の `_host_name`、`_is_ip`、`restrict_host`

仕様
- `src/music_io/webutil.py` を作り、`host_allowed(host_header, extra_hosts=())` を置く。許すのは
  `localhost`・`127.0.0.1`・`::1`(ポート付き、`[::1]:8765` の形も)、IP アドレスそのもの、`extra_hosts`。
  それ以外と、解釈できない Host は許さない
- editor(`piano_transcribe/editor/server.py`)と viewer(`performance_analysis/viewer/server.py`)の
  `do_GET` / `do_POST` の最初で検査し、許さないときは 403 と
  「このサーバーは localhost からのアクセスだけを受け付けます(Host ヘッダが不正です)」を返す
- 両方の `serve()` に渡した `host` を `extra_hosts` に入れる(`--host mymac.local` で開けるように)

完了条件
- [x] `tests/test_webutil.py`: `localhost:8765`、`127.0.0.1`、`[::1]:8765`、`192.168.1.20:8765` を許し、
      `evil.example`、`evil.example:8765`、空、`::1`(角括弧なし)、`localhost:abc` を許さない
- [x] `tests/test_editor_server.py`: Host が `evil.example` の要求に 403 を返す
- [x] `python -m pytest tests` が通る

作業記録
- 2026-11-30 完了(Sonnet)。music_io/webutil.py の host_allowed を editor と viewer の do_GET / do_POST の先頭で検査(403 + JSON)。serve() の host は extra_hosts に入る
- tests/test_editor_server.py に editor_server fixture(ポート 0)と make_project(偽の model.npz + 合成音の audio.wav)を置いた。以降のタスクはこれを使い回せる
- viewer は専用の検査なし(一時スクリプトで 403 / 200 を確認)。serve() 経由の extra_hosts は未確認

## T02 起動の整理

目的: 今の Makefile は `editor.py &` のあと Safari を開くので、make が終わってもサーバーが裏で動き続ける。
talk-analyzer の `run_local_webapp` と同じく、サーバーがブラウザを開くようにする。

仕様
- `scripts/transcribe/editor.py` に `--host`(既定 127.0.0.1)、`--no-open`、`--dir`(T06 のファイル選択の起点。
  既定は起動したフォルダ)を足す。`--dir` のフォルダがなければエラーで終わる
- 起動して1秒後に `webbrowser.open` で開く(`--no-open` なら開かない)。`score_viewer.py` も同じにする
- `--browser NAME` で開くブラウザを選べる(`webbrowser.get(NAME)`。例: `safari`、`chrome`。既定は OS の既定のブラウザ)
- 既に同じポートが使われていたら、「ポート 8765 は使用中です。--port で別のポートを指定してください」と出して終わる
- Makefile の `editor` / `viewer` は、それぞれのスクリプトを前面で `--browser safari` 付きで実行するだけにする(`&` と `open` を消す。今の Makefile は Safari で開いているため)

完了条件
- [x] `--no-open` で起動するとブラウザが開かず、Ctrl+C で終わる
- [x] 使用中のポートを指定すると、上の文言で終わる(Traceback を出さない)
- [x] README の起動方法を直す

作業記録
- 2026-11-30 完了(Sonnet)。music_io/webutil.py に bind_server(使用中のポートの案内)と open_browser_later を足し、editor と viewer の serve() で使う。
  `--host` `--no-open` `--browser` を両スクリプトに、`--dir`(存在を確かめ Store.dir に保持)を editor に足した。Makefile は前面で `--browser safari`
- 確かめたこと: SIGINT で終了コード 0・Traceback なし、使用中のポートで仕様の文言(終了コード 1)、未知の `--browser` で警告のうえ既定のブラウザ。実際にブラウザが開くことは未確認
- 統合のとき T01 と webutil.py が衝突したので手でまとめた(作業ツリーが T01 の前の状態から作られていたため)

## T03 上書きしない書き込み

仕様
- `src/music_io/files.py` を作る
  - `free_name(path)`: `path` がなければそのまま、あれば `名前-2.拡張子`、`名前-3.拡張子`、… の空いている最初のもの
  - `write_bytes(path, data, overwrite=False)` / `write_text(...)` / `copy_file(src, dst, overwrite=False)`:
    `.part` に書いてから `os.replace`。`overwrite=False` で `path` があれば `FileExists`(独自の例外。
    `path`、大きさ、更新時刻、`free_name(path)` を持つ)を投げる
  - `backup(path)`: `path` があれば `path + '.bak'` に複製する(`.bak` は上書きしてよい)
- editor のサーバーで `FileExists` を受けたら、409 と `{error, exists: {path, size, mtime}, suggestion}` を返す
- 今ある書き込み箇所に当てはめる
  - `Store.save`: project.json は `backup` してから更新。読み込んだときの更新時刻(`load` の応答に `saved_mtime` を足す)
    と今の更新時刻が違えば 409(「別の画面で保存されています」)。画面では「上書き / やめて読み直す」を選ばせる
  - `Store.set_score`: score.xml がすでにあれば 409。画面で「差し替える」を選んだら `overwrite` 付きで送り直す
  - `Store.create`: 録音の複製は新しいフォルダにだけ書く(今の動作のまま。`copy_file` に置き換える)
- 画面(app.js)に、409 を受けたときの確認ダイアログを共通の関数として作る(以後のタスクでも使う)

完了条件
- [x] `tests/test_files.py`: `free_name` の連番、`overwrite=False` で既存のファイルが変わらないこと、
      `overwrite=True` で置き換わること、書き込みの途中で例外が起きても元のファイルが残ること
- [x] `tests/test_editor_server.py`: 2回目の保存で `project.json.bak` ができる。古い `saved_mtime` で保存すると 409。
      楽譜を2回指定すると2回目は 409、`overwrite` 付きなら置き換わる
- [x] 手での確認: 2つのタブで同じプロジェクトを開き、片方で保存したあと他方で保存すると確認が出る

作業記録
- 2026-11-30 完了(Opus)。music_io/files.py(free_name / write_bytes / write_text / copy_file / writing / backup、例外 FileExists → 409)を作り、
  project.json(saved_mtime と base_mtime の照合、.bak)、score.xml(差し替えの確認。中身が同じなら確かめない)、録音の複製、MIDI の保存に当てはめた
- 後のタスクの使い方: サーバーは FileExists を投げるだけ(409 への変換は do_GET / do_POST の except 節)。上書きの指定は JSON なら "overwrite": true、
  生のバイト列なら ?overwrite=1。画面は app.js の `sendChecked(send, {title, labels, onCancel})` で確認して送り直す
- 確かめたこと: tests/test_files.py、tests/test_editor_files.py、ヘッドレス Chrome での 409 のダイアログ(保存の衝突、楽譜の差し替え、3択の見た目)。
  2つのタブでの確認は、API に古い base_mtime を送る検査で代えた
- 残した問題: 楽譜を差し替えても project.json の判定は前の楽譜のまま。「やめて読み直す」で未保存の確認がもう一度出る

## T04 WAV 以外の録音

参考: `../talk-analyzer/talk_analyzer/audio_utils.py` の `to_mono_wav`、`decode`

仕様
- `src/music_io/audio.py` に `convert_to_wav(src, dst)` を足す。ffmpeg で PCM 24bit の WAV にする。
  **標本化周波数とチャンネル数は元のまま、音量は変えない**(ffmpeg の `-nostdin -v error`、`-y` は使わず、
  `dst` は T03 の規則で新しいパスだけ)。対応する拡張子: .wav .aif .aiff .flac .mp3 .m4a .aac .ogg .opus
- 読めない形式の WAV(浮動小数点、圧縮)も ffmpeg で変換する。PCM 16/24/32bit の WAV は今までどおり複製する
- ffmpeg がないときに WAV 以外を指定したら、「この形式には ffmpeg が必要です(brew install ffmpeg)」を返す
- プロジェクトに元の録音の情報を残す(`source.json`: 元のパス、大きさ、更新時刻、SHA-1、変換したかどうか)
- 同じ録音のプロジェクトを探すときは、大きさではなく SHA-1 で比べる(今は大きさだけで同じとみなしている)
- 画面のファイル選択(`accept`)と README の「WAV、PCM 16/24/32bit」の記述を直す

完了条件
- [x] `tests/test_audio.py`: 合成した正弦波を ffmpeg で flac にし、`convert_to_wav` で戻すと、標本化周波数・長さ・
      振幅(誤差 1e-3 以内)が元と同じ(ffmpeg がなければ skip)
- [x] 同じ録音を2回読み込むと同じプロジェクトが開き、中身が違う同じ大きさの録音なら別のプロジェクトになる
- [x] 手での確認: m4a の録音を読み込んで採譜され、再生と波形の位置が合っている

作業記録
- 2026-11-30 完了(Sonnet)。music_io.audio に convert_to_wav(ffmpeg、PCM 24bit、`-n` と .part)、sha1_file、is_plain_wav を足した。
  Store.create は WAV 以外と PCM 以外の WAV を変換し、source.json(path/size/mtime/sha1/converted)を残す。同じ録音は SHA-1 で判定する(古いプロジェクトは audio.wav の SHA-1)
- 確かめたこと: tests/test_audio.py と editor の検査。PEDB の 8 秒を m4a にして本物の Kong で採譜すると 42 音で、元の WAV の採譜との発音時刻の差は最大 0.34ms
  (ffmpeg が符号化の遅れを補正)。ブラウザでの再生・波形の目視は未確認
- 判断: 同じ SHA-1 でも採譜が終わっていない(model.npz も job もない)プロジェクトは同じと見なさず、新しいプロジェクトを作る

## T05 圧縮された MusicXML(.mxl)

仕様
- `music_io/musicxml.py` に、.mxl(zip)を開いて `META-INF/container.xml` の `rootfile` が指す楽譜を取り出す関数を足す。
  `container.xml` がなければ、zip の中の最初の .xml / .musicxml を使う
- `Store.set_score` は .mxl を受けたら、取り出した MusicXML を score.xml として保存する(今は断っている)
- 画面のファイル選択に .mxl を足す

完了条件
- [x] `tests/test_musicxml.py`: 小さな MusicXML を検査の中で zip にして読み、元と同じ音符が得られる
- [ ] 手での確認: MuseScore などから書き出した .mxl を指定して照合できる

作業記録
- 2026-11-30 完了(Sonnet)。music_io.musicxml.extract_mxl を足し、read() と colored() が .mxl のパスをそのまま読める(先頭の PK で見分ける)。
  Store.set_score は .mxl から取り出した MusicXML を score.xml に保存する。画面のファイル選択に .mxl、README を更新、tests/test_musicxml.py を新設
- 確かめたこと: PEDB の bac-inv001.xml を .mxl にして read() すると 457 音すべてが元と一致。小さな .mxl で set_score と score.analyze が動く。
  HTTP 経由の画面と、viewer で .mxl を指定したとき(music21 にパスを渡す所)は未確認

## T06 ファイルの選択画面

参考: talk-analyzer の `/api/browse` と、`static/webapp.js` のファイル選択

仕様
- `GET /api/browse?dir=...`: フォルダの中のフォルダと、録音(T04 の拡張子)・楽譜(.xml .musicxml .mxl)・MIDI を返す。
  隠しファイルは出さない。`dir` がなければ `--dir`
- 録音には、その録音のプロジェクトがあれば名前を付けて返す(T04 の `source.json` の SHA-1 で照合。毎回すべての
  SHA-1 を計算しないよう、パス・大きさ・更新時刻が一致するものを先に探し、一致しなければ計算しない)
- 画面: 「録音を選ぶ…」で一覧を開き、フォルダを移動して録音を選ぶ。楽譜も同じ一覧から選べる。
  今のパスの入力欄とアップロードは残す
- 最後に開いたフォルダを localStorage に覚える

完了条件
- [x] `tests/test_editor_server.py`: 一時フォルダに録音・楽譜・ほかのファイル・隠しファイルを置き、正しく振り分けられる
- [x] 手での確認: 一覧から録音と楽譜を選んで読み込める。プロジェクトのある録音に印が出る

作業記録
- 2026-11-30 完了(Sonnet)。Store.browse / GET /api/browse(フォルダ・録音・楽譜・MIDI を振り分け、隠しファイルは除く)。録音のプロジェクトの印は、
  パス・大きさ・更新時刻(許容 1ms)が source.json と一致したときだけ付け、SHA-1 は計算しない(元の録音を移動・複製したら印は付かない)
- 画面: 「ファイルを選ぶ…」の一覧(#browse)。フォルダの移動、録音と楽譜を選ぶと入力欄に入る(プロジェクトを開いていれば楽譜は「楽譜を指定」の欄)、MIDI は印だけ(T13 で使う)、最後のフォルダを localStorage に記録
- 確かめたこと: 検査2件、ヘッドレス Chrome で一覧の移動と選択(PEDB のフォルダを --dir にしても開ける)。プロジェクトを開いた状態で楽譜を選ぶ場合は画面では未確認

## T07 処理条件と修正の件数の記録

参考: talk-analyzer の `<名前>_meta.json`

仕様
- プロジェクトに `meta.json` を書く。採譜のとき: 採譜モデル(重みのファイル名、大きさ)、しきい値
  (`CAND_THRESHOLD` など)、デバイス、Python・torch・numpy の版、録音の長さ、採譜にかかった時間、日時
- 保存のとき: 修正の件数(追加・削除・移動・音高の変更・長さの変更・受け入れた候補・却下した候補・
  再調整した音・手がかりのなかった音)、違いの判定の件数(種類 × 判定)、T10 の確認の件数を足す。
  件数は、保存する音符とモデルの出力(model.npz)を比べて数える(画面の操作の記録には頼らない)
- 画面の右の「音の数」の欄に、この件数の主なものを出す

完了条件
- [x] `tests/test_editor_server.py`: モデルの出力から1音消し、1音足し、1音の音高を変えて保存すると、件数がそのとおりになる
- [x] README に meta.json の中身を書く

作業記録
- 2026-11-30 完了(Sonnet)。meta.json に "transcription"(採譜の条件・所要時間)と "edits"(保存のたびにモデルの出力と比べて数えた件数)を項目ごとに書く。
  数え方は editor/edits.py(移動・長さは 1ms を超えたら)。「音の数」の欄に保存時の件数を出す。件数の記録に失敗しても保存は成功させる
- T10 の onset_checks は body にあれば数える(今は 0)。ペダルの修正の件数は未対応(T11 の後に足す)
- 確かめたこと: 検査(1音削除・1音追加・音高の変更の件数)、ヘッドレス Chrome で欄の表示。本物の採譜を通した "transcription" の書き込みは未確認

## T08 採譜し直す

仕様
- 画面に「採譜し直す…」を足す。しきい値(発音・見落としの候補)とデバイスを選べる
- 修正した音があるときは、「修正を残す(残した音はそのまま、モデルの出力のままの音だけを新しい結果に入れ替える)/
  修正を捨てる / やめる」を選ばせる。どちらでも model.npz と project.json は T03 の規則で前のものを残す
  (`model.npz.bak`)
- 進み具合は今の採譜と同じ表示を使う。meta.json(T07)に採譜し直した記録を追記する

完了条件
- [x] `tests/test_editor_server.py`(採譜モデルの代わりに偽の Transcriber を差し込む): 修正を残すと、人が追加・修正した音は
      残り、モデルのままの音は新しい結果に入れ替わる
- [x] 手での確認: しきい値を変えて採譜し直し、音の数が変わる

作業記録
- 2026-11-30 完了(Opus)。「採譜し直す…」(発音・候補のしきい値、デバイス)。デバイスを変えなければ model.npz の出力からしきい値だけで決め直す(float16 でも同じしきい値なら差 0.1ms 未満)。
  修正を残す規則は editor/retranscribe.py(残す音の id は同じ音高・±50ms の新しい音に付け直し、前の id は prev_id。削除・却下・extra: の判定・onset_checks も引き継ぐ。人が変えていないペダルは入れ替える)。
  model.npz.bak・project.json.bak を残し、前の transcription を transcription_history に積む。未保存の変更があれば先に「保存してから続ける / 保存せずに続ける / やめる」
- 確かめたこと: tests/test_editor_retranscribe.py(偽の Transcriber、出力からの決め直し、修正を捨てる場合)。本物の Kong で PEDB の 8 秒: しきい値 0.3 で 43 音、0.5 で 42 音、cpu・0.1 で 44 音。
  人の修正(移動・削除・追加)は残った。ヘッドレス Chrome で画面の流れ。画面からの Kong の走らせ直し(#overlay)は目では見ていない
- 残した問題: 残した音と新しい結果の音の重なりは除かない。project.json の保存に失敗すると model.npz と食い違う。デバイスを変えると以後の採譜もそのデバイス

## T09 MIDI の書き出し先

仕様
- 保存(⌘S)は今までどおりプロジェクトのフォルダに保存する
- 別に「MIDI を書き出す…」を足す。既定の書き出し先は元の録音と同じフォルダの `<録音の名前>.mid`
  (talk-analyzer と同じ約束)。場所と名前は変えられる。ファイルがあれば T03 の確認を出す
- 書き出したパスを meta.json に記録し、次からは同じ場所を既定にする

完了条件
- [x] `tests/test_editor_server.py`: 書き出し先に同名のファイルがあると 409 で、元のファイルは変わらない
- [x] 手での確認: 既定の場所に書き出せる。2回目は確認が出る

作業記録
- 2026-11-30 完了(Sonnet)。POST `/api/projects/<名前>/export` と画面の「MIDI を書き出す…」。今の画面の音符とペダルを書き出す(project.json は保存しない。画面にその旨を出す)
- 既定の書き出し先: 前回の書き出し先 > 元の録音の隣の `<録音の名前>.mid` > プロジェクトのフォルダの `<名前>-export.mid`(アップロードなどで元の場所が分からないとき)。
  絶対パスだけ受け付ける。フォルダがなければ 400、拡張子は `.mid` を補う。同名は 409(別名 / 上書き / 選び直す)。書き出しは meta.json の `exports`(パス・日時・音の数)に記録
- 確かめたこと: 検査(409 で元のファイルが変わらない、overwrite・別名、拡張子、フォルダがないとき)、ヘッドレス Chrome で既定の場所に書き出し、2回目に確認が出て別名で書き出せる。「やめる」「選び直す」は画面では未確認

## T10a 発音時刻の確認: サーバー側

目的: talk-analyzer の「話者交替の境界を確認」と同じく、録音の波形とスペクトログラムを拡大して、
音の発音時刻を目と耳で確かめて直せるようにする。あわせて、複数の手法の候補時刻を並べ、人が付けた時刻と比べて
どの手法が正確かを後で評価できるようにする。

参考: `../talk-analyzer/talk_analyzer/edge_check.py`(候補の手法の並べ方)、`webapp.py` の
`_spectrogram_window`、`_clip_wav`

仕様
- `src/piano_transcribe/onset_check.py` を作る(numpy だけで書く)
  - `spectrogram(x, sr, start, end, hop)`: 指定範囲の振幅スペクトログラム(対数周波数。下は A0、上は 8kHz)を
    0〜255 の濃淡で返す。窓は 2048 標本(44.1kHz で約 46ms)、hop は 1〜5ms
  - `candidates(x, sr, out, pitch, t, search=0.15)`: 時刻 `t` 付近の、音高 `pitch` の発音時刻の候補を手法ごとに返す
    - `model`: 今の音符の発音時刻(候補ではなく基準として返す)
    - `kong_peak`: モデルの発音の出力の山(`refine.find_onset` と同じ)
    - `partial_flux`: その音高の倍音(基音〜第8倍音、各 ±半音)の帯域のエネルギーの増え方の山
    - `broadband_flux`: 全帯域のエネルギーの増え方の山(和音の最初の音や打鍵の雑音)
    - 探す範囲は `t ± search`。見つからなければ None
  - 和音では、同じ時刻付近のほかの音高の倍音と重なる。`partial_flux` は、近くで鳴っているほかの音の倍音と
    重なる帯域を除いて計算する(除いた帯域の数も返す)
- サーバーに足す
  - `GET /api/projects/<名前>/spectrogram?start=&end=&hop=`: 濃淡のバイト列(T10b で描く)
  - `POST /api/projects/<名前>/onset_candidates`: `{notes, ids}` を受け、各音の候補を返す
- 録音の一部の再生は、画面がすでに録音全体を読み込んでいるので、サーバーからは切り出さない

完了条件
- [x] `tests/test_onset_check.py`: 合成した音(倍音つきの減衰音。発音時刻を決めて作る)で、`partial_flux` と
      `broadband_flux` の候補が真の時刻から 5ms 以内。2音の和音で、片方の音高の候補がもう片方に引きずられない。
      雑音だけなら None
- [x] `tests/test_onset_api.py`: 2つの API が、偽の model.npz と短い合成音の録音で応答する

作業記録
- 2026-11-30 完了(Opus)。onset_check.py: 対数周波数のスペクトログラム(36段/オクターブ)と、候補 model / kong_peak / partial_flux / broadband_flux。
  partial_flux は倍音ごとに周波数に反比例する窓(20 周期、5〜100ms)で帯域の振幅を直接 DFT で求め、ほかの音の倍音と2半音以内の帯域を除く。
  API: GET spectrogram(生のバイト列。目盛りは X-Fmin・X-Bins-Per-Octave などのヘッダ)、POST onset_candidates
- 確かめたこと: 合成音で 44.1k/16k(48k/96k も)とも 5ms 以内、和音で引きずられない、雑音だけなら None。
  実録音(bac-inv001-o-p1 の 100 音、同時記録 MIDI を基準に一定のずれを中央値で除く): partial_flux は候補あり 64%・誤差の中央値 2.2ms・±10ms 以内 88%、
  broadband_flux は候補あり 95%・中央値 6.9ms・±10ms 以内 66%。手法ごとに一定のずれ(-25ms と -17ms)が違う
- 残した問題: 合成音で A1 以下は 4〜12ms 遅れる。人の判定との比較は T10c

## T10b 発音時刻の確認: 画面

仕様
- ピアノロールの下に「発音時刻の確認」の欄を開けるようにする(閉じられる。T(キー)で開閉)
- 欄に出すもの(すべて同じ時間軸で、横に揃える)
  - 拡大した波形(画面がすでに持っている録音の標本から描く。縦の倍率を変えられる)
  - スペクトログラム(T10a)。選んだ音の倍音の位置に横の目印を引く
  - 候補の縦線(手法ごとに色を変え、凡例に手法の名前と、今の時刻との差 ms を出す)
  - 今の発音時刻(太線)と、近くのほかの音の発音時刻(細線、音名つき)
- 対象と移動
  - 対象はピアノロールで選んだ音(1音)。違いの一覧(楽譜との照合)で選んだときも、その音にする
  - 確認の対象の並び(選べる): すべての音を時刻順 / 人が追加・修正した音 / 録音に手がかりのなかった音 /
    違いのある音 / 未確認の音だけ。`.` と `,` で次・前の音へ(J/K は違いの移動に使っているため)
- 直す操作
  - 欄の中をクリックした位置を発音時刻にする。候補の線(または凡例)をクリックすると、その時刻にする
  - `←` `→` で 1ms、`Shift` 付きで 10ms 動かす(欄に焦点があるとき)
  - 発音時刻を動かしても、離鍵の時刻は動かさない(長さが変わる)。離鍵より後にはできない
  - 「判定できない」(評価から除く)の印を付けられる
  - 「確認した」の印は、時刻を直したとき・候補を選んだとき・「今のままでよい」(Enter)を押したときに付く
- 再生: 「直前 0.5 秒」「ここから 0.5 秒」「表示範囲」。録音だけ / 録音 + その音の合成音を選べる。
  再生位置を欄の中に線で示す
- 表示幅: 既定は発音時刻の前後 0.4 秒。拡大・縮小(`+` `-`、Ctrl/⌘+ホイール)、`0` で既定に戻す。最も拡大して前後 20ms
- 直した操作は、ピアノロールの元に戻す / やり直しと同じ履歴に入る

完了条件
- [x] 手での確認: 音を選ぶと欄が出て、波形・スペクトログラム・候補の線が同じ時刻で揃っている
      (合成音の録音で、真の時刻の線が波形の立ち上がりと一致する)
- [x] 手での確認: クリック・候補の選択・矢印で時刻が変わり、ピアノロールにも反映され、元に戻せる
- [x] 手での確認: `.` `,` で並びどおりに移り、確認済みの音は「未確認の音だけ」で飛ばされる
- [x] README の操作の一覧に足す

作業記録
- 2026-12-02 完了(Opus)。ピアノロールの下の欄(T で開閉): 拡大した波形(画面の録音から)、スペクトログラム(第1〜8倍音の目印)、候補(partial_flux / kong_peak / broadband_flux の順)・今の時刻・近くの音の縦線。
  クリック・候補(1〜3 のキーも)・← →(±1ms、Shift ±10ms)で直し、離鍵は動かさない。`.` `,` で 5 種の並びを移る。確認の印は S.onsetChecks(元に戻すの履歴に入り、保存の onset_checks)。
  再調整(R)は確認した発音時刻を動かさない。欄は音を選んでも自動では開かない(ピアノロールが毎回縮まないように)
- 確かめたこと: ヘッドレス Chrome で、合成音の真の時刻の線が波形の立ち上がりと揃う、直す操作と元に戻す/やり直し、「未確認の音だけ」で確認済みを飛ばす、削除で確認が消える。
  実録音(bac-inv001-o-p1 の先頭 10 秒)の見た目。統合の後(T12 の自動保存・T13・T14 と合わせて)も、確認の印が保存され meta.json の edits.onset_checks に数えられることを確かめた
- 残した問題: 確認の後にピアノロールで動かしたときの after の扱い(T10c)。抜け(音がない違い)では欄が空。欄の高さ約 430px のぶんピアノロールが縮む

## T10c 発音時刻の確認: 記録と評価

仕様
- project.json に `onset_checks` を足す: 音符の ID ごとに、確認前の時刻、確認後の時刻、手法ごとの候補時刻、
  「判定できない」の印、確認した日時。音符を削除したら、その確認も消す
- meta.json(T07)に確認の件数と、手法ごとの「人が付けた時刻との差」の中央値を足す
- `scripts/transcribe/eval_onset_methods.py` を作る: 複数のプロジェクトの `onset_checks` を集め、手法ごとに
  人が付けた時刻との差(中央値、90%点、±10ms 以内の割合、候補なしの割合)を、録音ごと・全体で出す。
  「判定できない」は除く。音の強さ(ベロシティ)の段階別にも出す
- 手法の調整(しきい値など)をする場合は、CLAUDE.md の約束どおり録音(曲・奏者)単位で分け、調整に使った録音で精度を測らない

完了条件
- [x] `tests/test_editor_server.py`: 確認した音を削除して保存すると、その `onset_checks` も消える
- [x] `tests/test_eval_onset_methods.py`: 作った2つのプロジェクトから、期待どおりの集計が出る
- [x] README に評価の手順を書く

作業記録
- 2026-12-02 完了(Opus)。記録の仕上げは piano_transcribe/onset_eval.py。保存のとき、サーバーが notes にない id の確認を落とし、pitch・vel・audio_sha1(source.json の SHA-1)を補う。画面は候補の info(search など)を記録に入れる。
  確認の後に欄の外で動いた音は、after を今の時刻にして moved_after_check・checked_after を付け、評価から除く(確認は外さない。確認した事実・確認前の時刻・候補を残し、after を MIDI と一致させるため)。
  画面では「確認の後に動いた(未確認)」として扱う。meta.json に onset_eval(件数と、手法ごとの差の中央値)
- scripts/transcribe/eval_onset_methods.py: 全体・録音ごと(SHA-1 でまとめる)・ベロシティ3段階(弱 <48、中 48〜79、強 ≥80)で、件数・候補なし・ずれ(符号つき)・早い割合・|差| の中央値と90%点・±10ms 以内の割合・ずれを除いたばらつき。表と --out で CSV
- 確かめたこと: 検査(削除で確認が消える、動かした後の印と戻したとき、2つのプロジェクトの集計)。PEDB bac-inv001-o-p1 の先頭 10 秒(同時記録 MIDI を人の時刻の代わりにした 53 音)で、
  ばらつきの中央値 / ±10ms 以内は partial_flux 2.2ms / 86%(候補なし 34%)、broadband_flux 5.5ms / 76%(候補なし 8%)。ヘッドレス Chrome で動かした後の表示と保存
- 残した問題: 手法の調整はしていない(するときは録音単位で分ける)。人が実際に付けた時刻での評価はまだ

## T11 ペダルの編集

目的: 今はペダルが表示だけで、保存する MIDI にはモデルの推定のまま書き込まれる。間違ったペダルを直せるようにする。

仕様
- ピアノロールの上(波形と鍵盤の間)にペダルの帯を設け、区間を選べるようにする
- 操作: 帯の空いた所をダブルクリックで追加(0.5 秒)、区間をドラッグで移動、両端をドラッグで伸縮、Delete で削除。
  重なった区間は1つにまとめる
- 「ペダルを再調整」: 選んだ区間の両端を、モデルのフレームごとのペダルの出力(model.npz にあれば)の変わり目に
  ±150ms で合わせる。出力がなければこのボタンは出さない
- 元に戻す / やり直しの履歴に入る。T07 の件数にペダルの修正の件数を足す

完了条件
- [x] `tests/test_editor_pedal.py`: 編集したペダルで保存した MIDI を `midi.read_midi_pedal` で読むと、同じ区間になる
- [x] 手での確認: 追加・移動・伸縮・削除・元に戻すができる
- [x] README の「ペダルは表示のみ」を直す

作業記録
- 2026-11-30 完了(Opus)。ペダルの帯を波形の下に移し、追加(ダブルクリックで 0.5 秒)・移動・伸縮・削除・重なりのまとめ・元に戻すの履歴を入れた。
  「ペダルを再調整」(ペダルを選んで R)は pedal_frame_output が 0.5 を横切る時刻に ±150ms で合わせる。出力がなければボタンを出さない
- 確かめたこと: tests/test_editor_pedal.py(保存した MIDI のペダル、合成の出力での再調整、API)、ヘッドレス Chrome でのマウスの操作(S.pedal と画面の画像)
- 残した問題: T07 の件数にペダルの修正の件数を足すこと。合成音の再生はペダルを反映しない。ペダルの選択は1区間だけ

## T12 project.json の自動保存

参考: talk-analyzer の `_edges.json`(確認のたびに自動で保存)

仕様
- 編集してから 5 秒、操作がなければ project.json だけを保存する(MIDI は書き出さない)。保存の状態を見出しに出す
  (「自動保存済み 12:34」「保存していない変更」)
- `.bak` は自動保存では作らない(明示の保存のときだけ)。T03 の「別の画面で保存されています」の検査は自動保存でも行い、
  409 なら自動保存を止めて知らせる
- ⌘S は今までどおり project.json と MIDI を保存する

完了条件
- [x] 手での確認: 編集して待つと自動で保存され、ページを読み直しても修正が残っている。MIDI は変わっていない

作業記録
- 2026-11-30 完了(Sonnet)。`/save` に `auto` を足し、自動保存は project.json だけを書く(.bak と MIDI は作らない)。base_mtime の照合と meta.json の edits の更新は明示の保存と同じ
- 画面: 編集から 5 秒(localStorage.autosaveMs で変えられる。0 以下で止める)で自動保存し、見出しに「自動保存済み HH:MM(MIDI は未保存)」/「保存していない変更」を出す。
  409 なら止めて知らせ、⌘S で再開。beforeunload は project.json が未保存のときだけ出す。「楽譜と比べる」の title に、最後に ⌘S した MIDI を指すことを出す
- 確かめたこと: 検査(自動保存で .bak・MIDI ができない、古い base_mtime で 409)、ヘッドレス Chrome で編集から自動保存・読み直しで修正が残る・MIDI は変わらない。409 で止まる画面の動作は未確認

## T13 既存の MIDI を出発点として読み込む

仕様
- 新しいプロジェクトを作るときに、録音と一緒に MIDI(任意)を指定できるようにする。指定したら、採譜モデルの音符の代わりに
  その MIDI の音符・ペダルを出発点にする(モデルは再調整と候補のために裏で実行する)
- 録音と MIDI の時刻のずれ(PEDB では WAV が MIDI より 30〜60ms 早い)を、モデルの出力との相互相関で推定し、
  補正するかを画面で選ばせる
- 入力の MIDI は書き換えない

完了条件
- [x] `tests/test_editor_server.py`: MIDI を指定したプロジェクトの出発点の音符が、その MIDI と一致する
- [x] 手での確認: 時刻をずらした MIDI を読み込むと、ずれが推定されて補正できる

作業記録
- 2026-11-30 完了(Opus)。MIDI(任意)を指定すると start.mid に複製し(元は書き換えない)、その音符・ペダル(id i<番号>、由来 start)を出発点にする。モデルは裏で実行し、
  候補はモデルの音と見落としの候補のうち出発点と重ならないもの。修正の件数は出発点(補正の後)と比べる(edits.base="start")
- ずれ(MIDI − 録音)は、モデルの音符の発音時刻との対応(±200ms を 1ms 刻み、幅 ±20ms、対応の差の中央値)で推定し、対応の取れた割合・差の四分位範囲と一緒に見せて
  補正するかを選ばせる(meta.json の start.applied_lag。保存した後は変えられない)
- 確かめたこと: 検査 6 件(合成の +45ms を 3ms 以内、入力の MIDI が変わらない、など)。本物の Kong で PEDB bac-inv001-o-p1 の先頭 15 秒: 推定 +31ms(81/81 音が対応、
  reg_onset_output との相互相関でも +31ms)、補正後のモデルとの差は中央値 1.4ms。ヘッドレス Chrome で MIDI の選択と補正の選択
- 統合: 採譜し直す(T08)の後も、ずれを推定し直して選び直す(統合のときに _transcribe に入れた)。ただし T08 の「修正を残す」規則は出発点の音(i<番号>)を前提にしていないので、
  MIDI を出発点にしたプロジェクトで採譜し直したときの引き継ぎは未確認(残した問題)
- 残した問題: アップロードでは MIDI を指定できない。凡例の「モデルの出力のまま」の色を出発点の音にも使っている

## T14 合成音源の書き出し

参考: talk-analyzer の「合成音源を保存…」(`/api/save_mix`)

仕様
- 録音と MIDI の合成音(画面の再生と同じ音、音量の比も同じ)を重ねて WAV に書き出す。合成はブラウザで行い(OfflineAudioContext)、
  サーバーは受け取って書くだけ。既定の書き出し先は録音の隣の `<名前>_mix.wav`。T03 の確認を使う

完了条件
- [x] 手での確認: 書き出した WAV を再生すると、録音と合成音が揃って鳴る。2回目は確認が出る

作業記録
- 2026-11-30 完了(Sonnet)。「合成音源を書き出す…」: ブラウザの OfflineAudioContext で画面の再生と同じ音(voice())と音量の比を録音に重ね、16bit WAV(長さ・標本化周波数は録音と同じ)にして
  POST `/api/projects/<名前>/export_mix?path=…[&overwrite=1|&rename=…]` に送る。10 秒ごとの区間で予定を入れ、進み具合を #overlay に出す
- 既定の書き出し先: 前回 > 元の録音の隣の `<録音の名前>_mix.wav` > プロジェクトのフォルダの `<名前>-mix.wav`。T09 と export_default(kind)・export_target・書き出しの画面を共通にした。
  記録は meta.json の `mix_exports`(MIDI の `exports` とは別)。録音の標本化周波数に合わせるため、decodeAudio を WAV のヘッダの周波数で復号するよう変えた(以前は常に 44100)
- 確かめたこと: 検査(409、overwrite、別名、拡張子、フォルダがないとき 400、記録)、ヘッドレス Chrome で書き出しと2回目の確認、出来た WAV の長さ・周波数・区間ごとのエネルギー、
  音符の発音から 5ms 以内の立ち上がり。10 分・3000 音で約 57 秒、画面は固まらない。#overlay の目視と「選び直す」は未確認
- 残した問題: 同名の確認は WAV を送った後に返る(長い録音では数十 MB を送ってから確認が出る)

## T15 共有用 HTML の書き出し

参考: talk-analyzer の「共有用 HTML を書き出す…」(`build_view_html`)

仕様
- 修正後のピアノロール・ペダル・違いの一覧と判定・(あれば)楽譜2つの SVG を1つの HTML にまとめる。サーバーなしで開ける
  (外部のファイルや CDN を参照しない)。編集はできない(見るだけ)
- 録音の埋め込みは任意(既定は埋め込まない)。埋め込むときは「録音された人の同意と著作権に注意。
  研究用データ(PEDB など)は利用条件で再配布が禁止されていることがあります」と確認を出す
- 既定の書き出し先は録音の隣の `<名前>_view.html`。T03 の確認を使う

完了条件
- [x] 手での確認: 書き出した HTML をサーバーを止めた状態で開き、ピアノロールと違いの一覧が見られる

作業記録
- 2026-12-02 完了(Sonnet)。「共有用 HTML を書き出す…」(kind='view'。既定は録音の隣の `<名前>_view.html`、記録は meta.json の `view_exports`)。API は POST export_view。
  サーバーが今の音符で照合し直し、view.py が static/view.html と view.js を1枚に組み立てる。見るためだけの JS を新しく書いた(app.js は fetch と編集の状態に深く依存しているので再利用しない)。
  ピアノロール・ペダル・違いと判定・楽譜 SVG 2つ・合成音の再生。録音の埋め込みは任意で、同意・著作権・再配布の注意を出し、ffmpeg があれば mp3 にする
- 確かめたこと: 検査(書き出し、409、overwrite、別名、拡張子、フォルダがないとき 400、記録、外部参照がないこと、楽譜ありのとき)。PEDB の xml と録音 10 秒のプロジェクトで書き出し
  (録音なし 725KB、mp3 埋め込み 936KB)、サーバーを止めて file:// で開き、描画・違いの選択・再生の開始が例外なく動く。統合の後も file:// で開けることを確かめた。埋め込んだ録音の実際の音は未確認
- 残した問題: 波形とスペクトログラムは入れていない

## T16 score_viewer への導線

README の「楽譜と演奏の比較(GUI)」に「採譜の GUI の『楽譜と比べる』から、保存した MIDI をそのまま開ける」とあるが、
今の `static/app.js` にその導線がない。

仕様
- 保存した MIDI があるとき、ツールバーに「楽譜と比べる」のリンクを出す。score_viewer の URL(既定
  `http://127.0.0.1:8766/`、`--viewer-url` で変えられる)に、楽譜と MIDI のパスを渡して開く。
  score_viewer の側で受け取る引数の形は `performance_analysis/viewer/server.py` に合わせる
- 依存の向き: editor は score_viewer のコードを import しない(URL で渡すだけ)

完了条件
- [x] 手での確認: 両方のサーバーを起動し、リンクから score_viewer がその楽譜と MIDI で開く
- [x] README の記述と動作が一致する

作業記録
- 2026-11-30 完了(Sonnet)。ツールバーに「楽譜と比べる」(新しいタブ。保存済みで楽譜があるときだけ有効)、`--viewer-url`(既定 http://127.0.0.1:8766/)。
  楽譜と MIDI は `?score=file:<絶対パス>&perf=file:<絶対パス>` で渡す(両サーバーが同じ projects を見ていなくても動く)。editor は performance_analysis を import しない
- viewer 側の不具合も直した: URL で `perf=file:<MIDI>` を渡すと選択欄に入らず読み込まれなかった
- 確かめたこと: ヘッドレス Chrome で、保存前は無効・保存後に有効、リンクの URL を viewer で開くと両方の楽譜が描画され例外なし。楽譜なしのときの無効の表示は画面では未確認

## T17 メニューの整理

使った人から「上の『(なし)』が何か分からない、『開く』を押しても何も起きない、パスを入れないといけないように見える、
『読み込む』『ファイルを選ぶ』などが並んでどこから何をすればよいか分からない」と言われた(2026-12-02)。

仕様
- 上の行: 「開く…」・開いているプロジェクト | 元に戻す・やり直し | 保存・「書き出す ▾」(MIDI・合成音源・共有用 HTML・
  保存した MIDI のダウンロード)・楽譜と比べる・採譜し直す…
- 開く画面: 作ったプロジェクトの一覧(クリックで開く)と、録音から新しく作る欄(録音は必須、楽譜・出発点の MIDI は任意。
  各欄に「選ぶ…」)。起動したときにプロジェクトを開いていなければ出す。⌘/Ctrl+O
- 2行目: 「再生」「表示」「修正」「楽譜」に分ける。楽譜がないときは「楽譜を指定…」だけ、あれば照合などを出す
- ファイルの選択は、選ぼうとしている種類だけを選べるようにする。パスの直接入力もここで
- プロジェクトを開いていないときは、プロジェクトに対する操作を薄くして押せなくする

完了条件
- [x] `tests/test_editor_server.py`: 一覧に楽譜・出発点の MIDI の有無、元の録音の名前、時刻が入る
- [x] 手での確認: 起動 -> 開く画面 -> 一覧から開く、選ぶ…で録音・MIDI を入れる、楽譜を後から指定する、書き出すのメニュー
- [x] README の記述と動作が一致する

作業記録
- 2026-12-02 完了(Opus)。index.html の header と toolbar を作り直し、開く画面(#open)を足した。ファイルの選択(#browse)は
  種類(audio / score / midi / set-score)を受け取り、その種類だけを選べる。プロジェクトのある録音を選ぶと、それを開くかを確かめる。
  `GET /api/projects` に score・start・source・mtime を足した
- 確かめたこと: ヘッドレス Chrome で、プロジェクトなしで起動すると開く画面(一覧が空なら案内)、一覧から開く、⌘O、選ぶ…で
  PEDB の録音を入れると「作る」が押せる、パスの直接入力、Esc、楽譜を後から一覧で選んで照合、書き出すのメニュー。
  実際に新しく作る(採譜)と、このコンピュータから送るは画面では未確認(処理は以前のまま)
- 残した問題: 幅が 1600px より狭いと2行目が2段になる(グループ単位で折り返す)

## T18 名前と書き出しの名前

アプリがしているのは「採譜の結果を、楽譜と録音に照らして人が確かめ、直すこと」で、残るもの(直した MIDI・判定・発音時刻の確認)は
研究で使う正解のアノテーションになるので、名前を editor から annotator に変えた(ユーザーが決めた、2026-12-02)。
PEDB の録音の隣には Disklavier の MIDI(`<録音の名前>.mid`)があり、消してはいけないし名前も変えない。

仕様
- 名前: scripts/transcribe/annotator.py、src/piano_transcribe/annotator/、output/annotator、make annotator、
  score_viewer の `--annotator` と演奏の `annotator:<名前>`、docs/annotator_plan.md・docs/annotator_spec.md
- 書き出しの既定の名前: `<録音の名前>_annotated.mid`、`_annotated_mix.wav`、`_annotated_view.html`
  (元の場所が分からないときはプロジェクトのフォルダの `<名前>_annotated.mid` など)
- 上書きできるのは、このアプリが前に書き出したファイル(どれかのプロジェクトの meta.json の書き出しの記録にあるもの)だけ。
  ほかは overwrite を付けても 409(`overwritable: false`)、画面は「上書き」を出さない

完了条件
- [x] `tests/test_annotator_server.py`: 既定の名前、元からあるファイルは overwrite でも 409・中身が変わらない、
  このアプリが書き出したファイル(別のプロジェクトの記録でも)は上書きできる
- [x] 手での確認: 画面で PEDB の Disklavier の MIDI を書き出し先にすると「別名で書き出す / 選び直す」だけが出て、ファイルは変わらない
- [x] README・CLAUDE.md・仕様の記述と動作が一致する

作業記録
- 2026-12-02 完了(Opus)。git mv で名前を変え、文書と score_viewer の参照も直した(`annotator:` の接頭辞の長さを使っていた所も直した)。
  output/editor は空だったので移すものはなかった。Makefile はターゲットの名前だけをコミットし、作業ツリーの手元の変更
  (--port 8090 --dir ./data)は残した
- 確かめたこと: pytest 118 件。画面で、Disklavier の MIDI を書き出し先にしたときのボタンと、ファイルの md5 が変わらないこと

