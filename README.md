# music-analyzer

楽譜と演奏を対応付けて、演奏の「楽譜からのずれ」（テンポ・タイミング・強さ）を分析するためのコード。
最初の題材は CrestMusePEDB 2nd edition（Disklavier による録音と同時記録MIDI、楽譜、対応付けの正解つき）。

## 構成

将来リポジトリを分けられるように、役割ごとにパッケージを分けている。

```
src/
  music_io/              共通の入出力(どの部分からも使う。他のパッケージに依存しない)
    midi.py              MIDIの読み書き(音符・ダンパーペダル)。外部ライブラリ不要
    audio.py             WAVの読み込み、標本化周波数の変換、WAV 以外の録音の変換(ffmpeg)、SHA-1
    pedb.py              PEDB の読み込み(fmt3x, match, 演奏名 -> 曲名)
    musicxml.py          MusicXML の読み込み(fmt3x と同じ形。PEDB の全曲で fmt3x と照合済み)、音符に色を付けた書き出し
  alignment/             楽譜と演奏の対応付け(共通の土台)      依存: music_io
    align.py             演奏の音と楽譜の音の対応付け(matchファイルと同じ形で出力)
    notation.py          違い(抜け・余分・弾き間違い・リズム)と、演奏を楽譜に書き起こす。Verovio での描画
  piano_transcribe/      録音 -> 演奏MIDI                      依存: music_io, alignment
    kong.py              高解像度ピアノ採譜モデル(Kong ら)。torch が必要
    refine.py            人が直した音を、録音(モデルのフレームごとの出力)に合わせて詰め直す
    onset_eval.py        発音時刻の確認の記録(onset_checks)の整え方と、候補の手法の評価の集計
    velocity.py          倍音エネルギーによるベロシティ推定(方法 B。比較用)
    editor/              採譜の確認・修正の統合 GUI(録音・MIDI・楽譜の照合と修正。ブラウザで開く)
    guided.py            楽譜情報つきの推定(学習済みモデルなし)、下書きの音の楽譜への割り当て
    evaluate.py          推定と正解の比較(音符単位のF1、発音誤差、ベロシティ、ペダル)
  score_analysis/        楽譜の分析                            依存: music_io
    melody.py            旋律の判定(暫定: 上段の最高音)
  performance_analysis/  楽譜と演奏MIDIの対比                  依存: music_io, score_analysis, alignment
    viewer/              元の楽譜と演奏から書き起こした楽譜を並べて表示する GUI
    note_table.py        音符1つを1行とする表(局所テンポ、タイミングのずれ、ベロシティ など)
scripts/
  transcribe/            editor.py, eval_transcription.py, report_kong.py, transcribe_to_midi.py, save_kong_frames.py,
                         eval_added_velocity.py, eval_refine_onset.py, eval_score_autofix.py, eval_onset_methods.py
docs/
  kong_evaluation.md     採譜モデルの詳しい評価(打鍵・離鍵・ベロシティ・ペダル)と改善の検討
  alignment_evaluation.md  演奏MIDIと楽譜の対応付けの評価、全自動の表と人手の表の比較
  performance/           score_viewer.py, make_note_tables.py, align_midi.py, eval_alignment.py, compare_note_tables.py,
                         check_musicxml.py, plot_tempo.py
tests/
  test_dependencies.py   上の依存の向きが守られているかの検査
```

採譜と演奏分析のあいだは、コードではなく MIDI ファイルで受け渡す。
分けるときは music_io を小さな共通パッケージとして切り出し、各リポジトリがそれに依存する形にする。

## 準備

### 環境の構築(uv)

[uv](https://docs.astral.sh/uv/) を使う。Python の版は `.python-version`、パッケージの版は `uv.lock` で固定しているので、
別のマシンでも同じ環境になる(uv の導入は macOS なら `brew install uv`)。

```sh
uv sync --locked --all-extras     # .venv を作り、uv.lock の版を入れる。Python 3.12 がなければ uv が取得する
source .venv/bin/activate         # 以下の python3 のコマンドは、この状態で実行する(または uv run python3 ...)
python3 -m pytest tests
```

- `--all-extras` を省くと numpy しか入らない。一部だけなら `--extra analysis --extra dev` のように指定する
- `uv sync` は `.venv` を `uv.lock` の内容に合わせるので、手で追加したパッケージは削除される
- 依存を変えるときは `pyproject.toml` を編集して(または `uv add`)`uv lock` を実行し、`pyproject.toml` と `uv.lock` を一緒にコミットする
- 版を上げるときは `uv lock --upgrade`。上げた後は採譜が動くことを確認する

### 採譜モデルの重み

```sh
# 採譜モデルの重み(約170MB、git の管理外)
mkdir -p models
curl -L -o "models/CRNN_note_F1=0.9677_pedal_F1=0.9186.pth" \
  "https://zenodo.org/record/4034264/files/CRNN_note_F1%3D0.9677_pedal_F1%3D0.9186.pth?download=1"
```

重みの場所は環境変数 `KONG_CHECKPOINT` でも指定できる。torch を使わない部分(guided、演奏分析)は numpy だけで動く。

## データ

データはリポジトリに入れない（PEDB は登録制の研究用データ）。場所は次の順で決まる。

1. 各スクリプトの `--data` 引数
2. 環境変数 `PEDB_DIR`
3. 既定値: リポジトリ直下の `data`(データの置き場所へのシンボリックリンクを各自で作る。例: `ln -s ../data data`。git の管理外)

出力は `output/`（git の管理外）に書かれる。

## 使い方

```sh
# 録音 -> MIDI
python3 scripts/transcribe/transcribe_to_midi.py --method kong --wav 録音.wav --out 推定.mid
python3 scripts/transcribe/transcribe_to_midi.py --method hybrid --perf bac-inv001-o-p1 --out output/bac-inv001-o-p1.est.mid
python3 scripts/transcribe/eval_transcription.py            # 3方式の比較 -> output/transcription/
python3 scripts/transcribe/report_kong.py                   # Kong の詳しい評価 -> output/transcription/kong_report/

# 楽譜と演奏の対比
python3 scripts/performance/make_note_tables.py             # 人手の match から -> output/note_tables/
python3 scripts/performance/make_note_tables.py --source kong   # 録音 -> Kong -> 自動の対応付け -> output/note_tables_kong/
python3 scripts/performance/align_midi.py --midi 演奏.mid --fmt3x 楽譜_fmt3x.txt --out 出力   # 任意の MIDI を対応付け
python3 scripts/performance/eval_alignment.py --source midi --split test    # 対応付けの評価
python3 scripts/performance/compare_note_tables.py output/note_tables_kong  # 自動の表と人手の表の比較
python3 scripts/performance/plot_tempo.py bac-inv001-o-p1 bac-inv001-s-p1 bac-inv001-o-p2 bac-inv001-s-p2

python3 -m pytest tests
```

## 採譜の確認・修正(GUI)

```sh
python3 scripts/transcribe/editor.py          # 起動するとブラウザで http://127.0.0.1:8765/ が開く(make editor でも同じ)
# オプション: --port 8765  --host 127.0.0.1  --projects output/editor  --dir ファイル選択の起点(既定は今のフォルダ)
#            --no-open(ブラウザを開かない)  --browser safari(開くブラウザ。知らない名前なら警告して既定のブラウザ)
# 同じポートが使われていれば「ポート 8765 は使用中です」と出て終わる。終了は Ctrl+C
```

1. 録音(WAV、FLAC、MP3、M4A、AAC、OGG、Opus、AIFF。WAV 以外と PCM 以外の WAV は ffmpeg で PCM 24bit の WAV に変換するので
   `brew install ffmpeg` が要る。標本化周波数・チャンネル数・音量は元のまま)のパスと、あれば楽譜(MusicXML)のパスを入れて「読み込む」か、「録音を選ぶ」。
   元の録音の情報(パス・大きさ・更新時刻・SHA-1・変換したか)はプロジェクトの source.json に残り、同じ録音(SHA-1 が同じ)を読み込むと既存のプロジェクトが開く。
   採譜モデルが MIDI を作る(初回はモデルの読み込みに約1分、採譜は録音の長さの約1/3の時間)。
   「ファイルを選ぶ…」は小さな一覧(--dir のフォルダから。最後に開いたフォルダを覚える)で、フォルダを移って録音・楽譜・MIDI を選ぶ。
   選ぶと入力欄にパスが入る(録音は「録音のパス」、楽譜は「楽譜のパス」。プロジェクトを開いていれば「楽譜を指定」の欄。MIDI は「MIDI(任意)」)ので、
   「読み込む」/「楽譜を指定」で実行する。録音・楽譜・MIDI は印で区別し、プロジェクトのある録音にはその名前が出る
   (パス・大きさ・更新時刻が source.json と一致したものだけ。SHA-1 は計算しない)。隠しファイルは出さない
   (サーバー側は `GET /api/browse?dir=...`)。
   楽譜は後から「楽譜を指定」/「MusicXML を選ぶ」でも指定できる(.musicxml / .xml / 圧縮された .mxl)。
   **既存の MIDI を出発点にする**: 「MIDI(任意)」に MIDI のパスを入れて読み込むと、採譜モデルの音符の代わりにその MIDI の
   音符・ペダルを最初の状態にする(別の採譜ソフトの結果や、Disklavier で同時に記録した MIDI を直すとき)。MIDI はプロジェクトの
   start.mid に複製し、元のファイルは書き換えない。モデルは裏で実行し(再調整・見落としの候補・ずれの推定に使う)、採譜が終わってから開く。
   録音と MIDI の時刻のずれ(MIDI の時刻 - 録音の時刻。PEDB の同時記録では +30〜60ms)を推定して見せるので、補正するかを選ぶ
   (補正すると音符とペダルをずらす。保存した後は変えられない)。推定は、ずれを ±200ms で 1ms 刻みに動かして、同じ音高のモデルの音が
   ±20ms にある MIDI の音の数が最大になる所を探し、そこで対応の取れた音の差の中央値を取る(モデルの音符の発音時刻は回帰の出力から
   求めた 10ms より細かい値なので、フレームの補間は要らない)。確からしさとして、対応の取れた音の割合(ずらさないときの割合も)と、
   差の四分位範囲を出す。PEDB の bac-inv001-o-p1 の先頭 15 秒では +31ms(81 音すべて対応、四分位範囲 2.7ms。
   reg_onset_output との相互相関の最大も +31ms)、補正後のモデルの音との差は中央値 1.4ms。
   候補は、モデルの音符と見落としの候補のうち出発点の音と重ならないもの。同じ録音でも、別の MIDI を出発点にすると別のプロジェクトになる
   (API: `POST /api/open` {path, score, midi}、`POST /api/projects/<名前>/start_lag` {apply})
2. スペースで再生。「録音 / MIDI / 両方」を切り替え、音量を調整して聴き比べる
3. ピアノロールで直す: ダブルクリックで追加、Delete で削除、ドラッグで移動(上下で音高)、右端で長さ、↑↓ で音高。
   「見落としの候補」を表示すると、モデルがしきい値未満で落とした音を点線で示す(ダブルクリックで受け入れ)。
   ダンパーペダルは波形の下の帯で直す: 空いた所をダブルクリックで区間を追加(0.5 秒)、ドラッグで移動、両端のドラッグで伸縮、
   Delete で削除(重なった区間は1つにまとまる)。「ペダルを再調整」(ペダルを選んで R)は、選んだ区間の両端を、
   モデルのペダルの出力(pedal_frame_output)が 0.5 を横切る時刻のうち ±150ms で最も近いものに合わせる
   (モデルの出力がないプロジェクトではボタンを出さない)。直したペダルは保存する MIDI(CC64)に入る
4. R(選択した音)/ Shift+R(修正した音すべて)で再調整: その音高・その時刻の近くで、録音に対するモデルの出力から
   発音時刻・ベロシティ・離鍵を決め直す。録音に手がかりがない音は赤い点線になり、指定した時刻のまま残る
   (下の「発音時刻の確認」で確かめた音は、再調整しても発音時刻を動かさない)
5. 発音時刻の確認(T、または「発音時刻の確認」で、ピアノロールの下に欄を開閉): ピアノロールか違いの一覧で選んだ1音の
   発音の前後(既定は前後 0.4 秒)を、拡大した録音の波形・スペクトログラム(選んだ音の第1〜8倍音の位置に横の点線)で示す。
   縦線は、今の発音時刻(太線)、近くのほかの音の発音時刻(細線、音名つき)、手法ごとの候補時刻(色つきの破線。凡例に今の時刻との差):
   1 倍音の帯域の増え方(partial_flux、実録音で最も正確)、2 採譜モデルの発音の山(kong_peak)、3 全帯域の増え方(broadband_flux、候補は多いが粗い)。
   - 直す: 欄の中をクリックした位置を発音時刻にする(候補の線の近くならその候補の時刻)。凡例か 1〜3 で候補を選ぶ。
     欄に焦点があるときは ← → で ±1ms、Shift 付きで ±10ms。離鍵は動かさない(離鍵より後にはできない)。
     Enter で「今のままでよい」。「判定できない」(評価から除く)の印も付けられる。直した操作は元に戻す / やり直しの履歴に入る
   - 移る: . / , で並びの次 / 前の音へ。並びは すべての音(時刻順)/ 人が追加・修正した音 / 録音に手がかりのなかった音 /
     楽譜との違いのある音 / 未確認の音だけ(確認した音・判定できない音を飛ばす)
   - 聴く: 直前 0.5 秒 / ここから 0.5 秒 / 表示範囲。録音だけか、録音 + その音の合成音。再生位置は欄の中の線
   - 表示: + / -(Ctrl/⌘+ホイール)で拡大縮小(最も拡大して前後 20ms)、0 で既定の幅、Shift+ホイールで左右。波形の縦の倍率を変えられる
   - 確認の印は保存の project.json の onset_checks(音符の ID ごとに before 確認前の時刻、after 確認後の時刻、
     candidates 手法ごとの候補時刻、info 候補を計算したときの探す範囲(search)などの付帯情報、unclear 判定できない、
     how 確認の方法、checked_at 日時。保存のときにサーバーが pitch・vel(その音の音高・ベロシティ)と
     audio_sha1(録音の識別。source.json の SHA-1)を補う。形は `src/piano_transcribe/onset_eval.py`)。
     音を削除すると、その確認も消える(サーバーも、保存する音符にない ID の確認を落とす)
   - 確認の後にピアノロールで発音時刻を動かした音(ドラッグ・矢印・再調整など)は「確認の後に動いた」になり、未確認と同じに扱う
     (「未確認の音だけ」の並びに入る。再調整で動く)。保存のときに after を今の時刻にそろえ、moved_after_check: true と、
     欄で確かめた時刻 checked_after を残す。評価からは除く。欄で確認し直すと印は消え、確かめた時刻に戻しても消える。
     確認を外さないのは、確認した事実・確認前の時刻・候補を残し、動かした件数も数えられるようにするため。
     after が常に保存した MIDI の時刻と一致するので、読む側は音符と突き合わせなくてよい
6. 楽譜を指定していれば、楽譜と照合した違い(抜け・余分・弾き間違い・リズム)が左に並ぶ。違いを選ぶと、
   ピアノロール・録音波形・元の楽譜・MIDI から書き起こした楽譜がその箇所に移る。違いごとに判定する:
   提案を当てはめる(A: 採譜の誤りとして MIDI を直す)/ 演奏どおり(O)/ 不明(U)。J / K で次・前へ。
   提案には録音の手がかりや検証での正しさが付く。自動では当てはめない(下の「楽譜を手がかりにした補正」)。
   編集のたびに少し待ってから照合し直す。楽譜の小節をクリックするとその時刻へ移り、再生中は楽譜が追従する
7. ⌘/Ctrl+S で保存。`output/editor/<名前>/` に project.json(修正・違いごとの判定の記録)と MIDI ができる。
   1世代前の project.json は project.json.bak に残る。別の画面(タブ)で先に保存されていたら、上書きするか、
   やめて読み直すかを確かめる。
   編集から5秒、操作がなければ project.json だけを自動で保存する(見出しに「自動保存済み 12:34」/「保存していない変更」/
   「MIDI は未保存」。MIDI と .bak は作らず、⌘S のときだけ。別の画面で保存されていれば自動保存を止め、⌘S で再開する。
   「楽譜と比べる」が指すのは最後に ⌘S で保存した MIDI)。楽譜を指定し直すときも、前の楽譜と違えば差し替えるかを確かめる
8. 「MIDI を書き出す…」で、今の画面の音符とペダル(保存していない変更も含む。project.json は保存しない)を好きな場所に MIDI にする。
   既定の書き出し先は、前回の書き出し先、なければ元の録音と同じフォルダの `<録音の名前>.mid`
   (アップロードで読んだ録音は元の場所が分からないので、プロジェクトのフォルダの `<名前>-export.mid`)。
   フォルダがなければ作らずにエラー(400)、拡張子が .mid / .midi でなければ .mid を付け、同名のファイルがあれば
   別名で書き出す / 上書き / 選び直すを確かめる(API: `POST /api/projects/<名前>/export` {path, notes, pedal, overwrite|rename})
9. 「合成音源を書き出す…」で、録音と MIDI の合成音(画面の再生と同じ音。今の画面の音符、録音・MIDI の音量のつまみの比のまま)を
   重ねた WAV(16bit、長さと標本化周波数は録音と同じ)を書き出す。合成はブラウザの中(OfflineAudioContext)で行い、進み具合を出す
   (10分の録音で約1分。画面は固まらない)。重ねて振幅が 1 を超えるときは全体を小さくする。既定の書き出し先は、前回の書き出し先、
   なければ元の録音と同じフォルダの `<録音の名前>_mix.wav`(元の場所が分からないときはプロジェクトのフォルダの `<名前>-mix.wav`)。
   フォルダがなければ 400、拡張子が .wav でなければ付け、同名のファイルがあれば MIDI と同じ確認が出る
   (API: `POST /api/projects/<名前>/export_mix?path=<パス>[&overwrite=1|&rename=<別名>]`、本文は WAV のバイト列)
   同じ流れで「共有用 HTML を書き出す…」は、見るだけの1枚の HTML(外部のファイル・CDN を参照しない。サーバーなしで開ける)を書き出す。
   中身は、修正後のピアノロール(音符・ペダル。拡大縮小・横にずらす・目盛りから再生)、違いの一覧と判定、楽譜があれば元の楽譜と
   MIDI から書き起こした楽譜の SVG(今の音符で照合し直して作る。小節の強調・クリックでその時刻へ)、発音時刻の確認の件数、
   meta.json の主な項目(採譜の条件・修正の件数。パスは入れない)。今の画面の状態(保存していない変更を含む)を送る。
   既定の書き出し先は、前回の書き出し先、なければ元の録音と同じフォルダの `<録音の名前>_view.html`(元の場所が分からないときは
   プロジェクトのフォルダの `<名前>-view.html`)。拡張子は .html を付ける。同名のファイルがあれば MIDI と同じ確認が出る。
   録音の埋め込みは任意(既定は埋め込まない)。埋め込むと録音を再生でき(音符の合成音との切り替え・両方)、ffmpeg があれば mp3(128k)に
   縮め、なければ WAV のまま(約 1.33 倍の大きさになる。画面に録音の大きさを出す)。確認の画面に「録音された人の同意と著作権に注意。
   研究用データ(PEDB など)は利用条件で再配布が禁止されていることがある」と出す。
   画面は `static/view.html` + `static/view.js` を `view.py` が1枚に組み立てる(編集の画面 app.js はサーバーへの fetch が前提なので再利用せず、
   見るための小さな JS を別に持つ。ピアノロールの色・鍵盤・目盛りと合成音は app.js に合わせた)。
   (API: `POST /api/projects/<名前>/export_view` {path, notes, pedal, judgments, onset_checks, include_audio, dirty, overwrite|rename})
10. 「採譜し直す…」で、発音のしきい値(モデルの既定 0.3。下げると弱い音も音符になる)・見落としの候補のしきい値(既定 0.1)・
   デバイス(cpu / mps / cuda のうち使えるもの)を変えて採譜し直す。デバイスを変えなければ、model.npz に残してある
   フレームごとの出力から、しきい値だけで決め直す(採譜モデルを走らせないので数秒。float16 で残した出力でも、
   同じしきい値なら発音時刻の差は 0.1ms 未満)。デバイスを変えたときだけ採譜モデルを走らせ直す。
   未保存の変更があれば先に「保存してから続ける / 保存せずに続ける / やめる」を、保存してある修正があれば
   「修正を残す / 修正を捨てる / やめる」を選ぶ。前の model.npz と project.json は model.npz.bak・project.json.bak に残る。
   修正を残すときの規則(`src/piano_transcribe/editor/retranscribe.py`):
   - 人が足した音・楽譜の提案で足した音・受け入れた候補・修正したモデルの音(動かした・音高や長さやベロシティを変えた・
     再調整した・発音時刻を確認した音)はそのまま残し、モデルの出力のままの音だけを新しい結果に入れ替える
   - 残す音の id は新しい結果に合わせて付け直す: 元の位置(同じ音高・発音 ±50ms)に新しいモデルの音があればその m<番号>、
     新しい候補にあれば c<番号>、どちらにもなければ u<番号>(人が足した音は元の id のまま)。前の id は prev_id に残る
   - 削除した音・却下した候補は、新しい結果の同じ音高・発音 ±50ms の音も削除・却下する
   - 違いの判定のうち余分な音(extra:<音符の id>)と発音時刻の確認は、新しい id に付け直す。
     人が変えていないペダルは新しい結果に入れ替える

プロジェクトの meta.json は処理条件と修正の件数の記録(項目ごとに更新し、互いを消さない)。
- `transcription`(採譜のとき): 日時、録音の長さ、採譜にかかった時間、採譜モデルの重みのファイル名と大きさ、
  デバイス、発音のしきい値(model_threshold。モデル本来 0.3、見落としの候補 cand_threshold は `CAND_THRESHOLD` 0.1)、
  Python・numpy・torch の版(分からなければ null)、音と候補の数、モデルの出力から決め直したか(reused_output)。
  採譜し直すと、前の `transcription` は `transcription_history` の末尾に積まれ、新しい `transcription` の
  `retranscribe` に引き継ぎの件数(残した音・引き継いだ削除・付け直せずに捨てた判定など)が入る
- `edits`(保存のとき。保存するたびに数え直す): 保存する音符とモデルの出力(model.npz)を比べた件数
  (MIDI を出発点にしたプロジェクトでは、出発点の音(ずれの補正の後)と比べ、`base: "start"` が付く)。
  notes(音の数)、added(追加)、deleted(モデルの音の削除)、moved(発音が 1ms 超動いた)、pitch_changed、
  length_changed(長さが 1ms 超変わった)、accepted/rejected/remaining_candidates、refined(再調整した音)、
  no_evidence(手がかりのなかった音)、judgments(違いの種類 × 判定の件数)、onset_checks(発音時刻の確認の件数)。
- `onset_eval`(保存のとき): 発音時刻の確認の件数(checks、unclear 判定できない、moved_after_check 確認の後に動いた、
  used 評価に使えるもの)と、手法ごと(model / kong_peak / partial_flux / broadband_flux)の 候補 − 人の時刻 の
  中央値 median_ms(符号つき。負なら候補が早い)・絶対値の中央値 abs_median_ms・候補のある数 n・候補なしの数 missing。
  録音をまたいだ評価は下の「発音時刻の候補の手法の評価」
- `start`(MIDI を出発点にしたときだけ): 元の MIDI のパス・大きさ・更新時刻・SHA-1、音とペダルの数(n_notes・n_pedal)、
  ずれの推定 `estimate` {lag(秒)、matched、matched_at_zero、n_notes、n_matched、spread_ms、method}、補正したずれ `applied_lag`(補正しないなら 0、選ぶ前は null)
- `exports`(MIDI を書き出すたびに足す配列): `{path, at, notes}`(書き出したパス・日時・音の数)。最後のものが次の既定の書き出し先。
- `mix_exports`(合成音源を書き出すたびに足す配列): `{path, at, seconds, sr}`。最後のものが次の既定の書き出し先(`exports` とは別)。
- `view_exports`(共有用 HTML を書き出すたびに足す配列): `{path, at, notes, bytes, audio}`(audio は埋め込んだ録音の形式 mp3 / wav、なければ null)。最後のものが次の既定の書き出し先。
  数え方は `src/piano_transcribe/editor/edits.py`。画面右の「音の数」の欄に主なものが出る

再生の MIDI の音は簡単な合成音(確認用。ペダルは再生に反映しない)。楽譜の機能には music21 と verovio が必要。

### 発音時刻の候補の手法の評価

画面の「発音時刻の確認」で人が確かめた時刻を正解として、候補の手法を比べる。

1. 録音ごとにプロジェクトを作り、発音時刻の確認の欄で音を確かめる(並びは「すべての音」か「未確認の音だけ」で順に。
   はっきりしない音は「判定できない」にする)。いろいろな強さ・音域の音を含め、1録音あたり数十音以上
2. 保存すると、プロジェクトの meta.json の `onset_eval` にその録音の手法ごとの差の中央値が入る
3. 複数の録音をまとめて集計する:
   ```sh
   python3 scripts/transcribe/eval_onset_methods.py --projects output/editor            # --projects の下のすべて
   python3 scripts/transcribe/eval_onset_methods.py --projects output/editor 名前1 名前2 --out output/onset_methods.csv
   ```
   全体・録音ごと(source.json の SHA-1 で同じ録音をまとめる)・ベロシティの段階ごと(既定は 弱 <48 / 中 48〜79 / 強 ≥80、
   `--vel-edges 48,80`)に、手法ごとの 件数、候補なしの割合、ずれ(候補 − 人の時刻の中央値。負なら候補が早い)、
   早い(候補が早い音の割合)、|差| の中央値・90%点・±10ms 以内の割合(候補のある音の中で)、
   ばらつき(その集まりの中央値を引いた後の |差| の中央値・90%点・±10ms 以内の割合)を出す。
   「判定できない」と「確認の後に動いた」の記録は除く。立ち上がりのどこを発音とみなすかが手法ごとに違い、
   一定のずれがあるので、ずれの列と、それを除いたばらつきの両方を見る
4. 手法の調整(しきい値・窓の長さなど)に使うときは、CLAUDE.md の約束どおり録音(曲・奏者)単位で分け、
   調整に使った録音で精度を測らない(1曲抜きの交差検証)。今はまだ調整していない

試しに、PEDB の bac-inv001-o-p1 の先頭 10 秒で、同時記録 MIDI の発音時刻(Kong の音との差の中央値 31.5ms を除く)を
人の時刻の代わりにした 53 音(2026-12-02、すべて ベロシティ 48 以上): ばらつきの中央値 / ±10ms 以内 / 候補なしは、
partial_flux 2.2ms / 86% / 34%、broadband_flux 5.5ms / 76% / 8%、kong_peak 1.3ms / 100% / 0%
(この試しでは正解の一定のずれを Kong の音に合わせたので、kong_peak のずれ 0 は作りによる)。
ずれは partial_flux +7.1ms、broadband_flux +12.2ms(T10a の試験と同じく、手法ごとに違う)

### 楽譜を手がかりにした補正を自動で当てはめない理由

`scripts/transcribe/eval_score_autofix.py`(PEDB、採譜モデルの出力、調整に使っていない曲)での正しさ:
楽譜にあって MIDI にない音を、録音の手がかり(発音の出力 0.1 以上)があるときに足す規則は 73%
(弾かれていなかった音を補ってしまう)。楽譜にない音を消す規則は、倍音 91%・再検出 88%・その他 79%。
どれも黙って直せる水準ではないので、根拠つきの提案として人が判定する。

## 楽譜と演奏の比較(GUI)

```sh
python3 scripts/performance/score_viewer.py   # 起動するとブラウザで http://127.0.0.1:8766/ が開く(make viewer でも同じ)
# --port 8766  --host  --no-open  --browser は採譜の GUI と同じ
```

- 楽譜: PEDB の演奏名(その曲の MusicXML)か、MusicXML のパス
- 演奏: PEDB の人手の対応付け / 同時記録MIDI / 採譜モデルの出力、採譜の GUI で保存した MIDI、MIDI のパス。
  人手の対応付け以外は、楽譜と自動で対応付ける
- 左に元の楽譜、右に演奏から書き起こした楽譜を表示する。書き起こしは元の楽譜の小節・拍子・調を型にし、
  演奏した音を置き直したもの(弾かれなかった音は休符、余分な音は格子に丸めた位置、装飾の実際の音は書かない)
- 違いに色を付ける: 赤 = 抜け(元の楽譜)/ 余分(演奏の楽譜)、橙 = 弾き間違い、紫 = リズム
  (その場のテンポで 1/4 拍かつ 80ms 以上のずれ。半拍以上ずれた音は演奏の楽譜でずれた位置に置く)
- 右の一覧をクリックすると、両方の楽譜がその小節に移る。種類ごとに一覧を絞り込める。スクロールは両方で合わせられる
- 採譜の GUI のツールバーの「楽譜と比べる」から、保存した MIDI と指定した楽譜を新しいタブで開ける(両方のサーバーを起動しておく。
  保存と楽譜の指定の両方があるときだけ有効。URL は `?score=file:<楽譜のパス>&perf=file:<MIDI のパス>`。
  score_viewer の場所が既定(http://127.0.0.1:8766/)と違うときは、採譜の GUI を `--viewer-url` 付きで起動する)

採譜モデルの出力を使うときの「違い」には、演奏の違いと採譜の誤りの両方が含まれる。採譜の GUI で直してから比べるとよい。
繰り返し記号は展開しない(楽譜に書かれた順のまま)。演奏の楽譜ではスラー・ペダル記号を省く。

## PEDB のファイルについて

- `*auto_match*.txt` の列: ID, 発音(秒), 離鍵(秒), 音名, 発音ベロシティ, 離鍵ベロシティ, チャンネル,
  対応状態(0=通常, 1=装飾音, -1=余分な音), 楽譜時刻(tick), 楽譜音ID, 誤り(0=正, 1=音高の誤り, 3=余分な音), 飛ばし。
  `//Missing` 行は演奏されなかった楽譜音。
- `*_fmt3x.txt`: `//TPQN` が四分音符あたりの tick 数。`//DuplicateOnsets` は2声部が共有する音(演奏は1回)。
- 録音(WAV)は同時記録MIDIより約30〜60ms早い一定のずれがある(時計の進みの違いは見られない)。

## 採譜の評価

Kong の詳しい評価と改善の検討は [docs/kong_evaluation.md](docs/kong_evaluation.md)。

`scripts/transcribe/eval_transcription.py`、PEDB 全100演奏、正解は同時記録MIDI(2026-11-19)。
guided の調整に使った8演奏(DEV)を除いた92演奏(TEST)の値。発音時刻は方式ごと・演奏ごとの一定のずれを差し引いた後。

| | guided | kong | hybrid |
|---|---|---|---|
| 音符F1(発音±50ms) | 0.68 | **0.96** | 0.85 |
| 適合率 / 再現率 | 0.67 / 0.69 | 0.95 / 0.96 | 0.74 / 0.98 |
| 発音+離鍵F1(正解をペダルで伸ばした音の終わり) | 0.25 | **0.79** | 0.70 |
| 一致した音の発音誤差の中央値 | 8.2ms | **1.9ms** | 1.9ms |
| 楽譜の音符単位の発音誤差 中央値 / ≤10ms | 14.9ms / 38% | - | 3.6ms / 65% |
| 楽譜の音符単位のベロシティ 相関 / 平均絶対誤差 | 0.56 / 10.4 | - | 0.70 / 8.4 |
| ベロシティ(一致した音) 相関 / 線形補正後の平均絶対誤差 | - | 0.88 / 6.0 | - |
| ペダル(10msごとの一致)F1 | - | 0.88 | - |

- kong: 楽譜を使わずに、どの演奏でも F1 0.86 以上。発音時刻はほぼ 2ms 以内。
  ベロシティは相関が高いが絶対値がずれる(補正なしの平均絶対誤差 15)。線形補正(1曲抜き交差検証)で 6 程度
- 離鍵: MIDI の note-off は鍵を離した時刻だが、kong は音が止んだ時刻(ペダルで伸びた音の終わり)を推定する。
  鍵を離した時刻で比べると F1 0.22 にとどまる。アーティキュレーションの分析にはこの違いに注意
- guided: 調整に使った8演奏(中央値 10.4ms)より、それ以外(14.9ms)で悪い。
  11演奏で DTW が全体として外れ、秒単位でずれる(ラフマニノフ、ベートーヴェン Op.13-1、ショパン ワルツ7番など)
- hybrid: kong の音を guided の予測時刻 ±150ms で楽譜の音符に割り当てる。割り当てられれば誤差は kong 並みだが、
  guided が外れた箇所では割り当てに失敗し、その誤りを引き継ぐ(割り当てられた割合 76%)。
  そのため「割り当てられない = 抜けた音」とみなす検出は使えない(適合率 0.12)。
  楽譜との対応付けは、録音のクロマではなく kong の MIDI と楽譜を直接対応付けるほうがよい(次の作業)
