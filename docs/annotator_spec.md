# 採譜の確認・修正 GUI(annotator)の仕様

名前は 2026-12-02 に editor から annotator に変えた(人が確かめて直した MIDI・判定・発音時刻の確認は、研究で使う正解のアノテーションになるため)。

使い方と処理の概要は README の「採譜の確認・修正(GUI)」。ここは細かい決まり・ファイルの形・API をまとめる。
コードは `src/piano_transcribe/annotator/`(サーバー `server.py`、画面 `static/`)、起動は `scripts/transcribe/annotator.py`。
拡張の経緯と各タスクの判断は `docs/annotator_plan.md` の作業記録。

## 起動のオプション

```sh
python3 scripts/transcribe/annotator.py
# --port 8765  --host 127.0.0.1  --projects output/annotator  --dir ファイル選択の起点(既定は今のフォルダ)
# --viewer-url http://127.0.0.1:8766/(「楽譜と比べる」の先)
# --no-open(ブラウザを開かない)  --browser safari(開くブラウザ。知らない名前なら警告して既定のブラウザ)
```

同じポートが使われていれば「ポート 8765 は使用中です」と出て終わる。終了は Ctrl+C。
Host ヘッダが localhost・IP 以外の要求は 403(DNS リバインディング対策、`music_io/webutil.py`)。

## プロジェクトのフォルダ

作業の単位は「プロジェクト」(`<projects>/<名前>/`)。

| ファイル | 中身 |
|---|---|
| audio.wav | 録音の複製(WAV 以外は ffmpeg で PCM 24bit の WAV に変換したもの) |
| source.json | 元の録音の記録(元のパス・大きさ・更新時刻・SHA-1・変換したか。同じ録音の判定に使う) |
| model.npz | 採譜モデルの結果(音符・ペダル・見落としの候補・フレームごとの出力)。採譜し直すと前のものは model.npz.bak |
| score.xml | 楽譜(MusicXML の複製。指定したときだけ) |
| start.mid | 出発点の MIDI の複製(作るときに MIDI を指定したときだけ)。画面の最初の音符・ペダルはこれ |
| project.json | 修正後の音符・ペダル・削除した音・違いごとの判定・発音時刻の確認(onset_checks)・保存時刻。1世代前は project.json.bak |
| meta.json | 処理条件と修正の件数(下の「meta.json」) |
| `<名前>.mid` | ⌘S で保存した MIDI |

## ファイルを書き換えない決まり

元からあるファイルを確かめずに上書きしない(`music_io/files.py`)。

- 書き出し先にファイルがあれば 409 と `{error, exists: {path, size, mtime}, suggestion, overwritable}` を返す。画面は
  「別名で書き出す(`名前-2.拡張子`、`-3`… の空いている最初のもの)/ 上書き / 選び直す」を確かめる
- **上書きできるのは、このアプリが前に書き出したファイルだけ**(どれかのプロジェクトの meta.json の exports / mix_exports /
  view_exports に記録があるもの)。それ以外(例: PEDB の Disklavier の MIDI)は overwrite を付けても 409(overwritable: false)で、
  画面は「上書き」を出さない
- 書き出しの既定の名前には `_annotated` を付け、元からあるファイルと名前がぶつからないようにする
- 上書きの指定は、JSON の本文なら `"overwrite": true`、生のバイト列の本文なら `?overwrite=1`
- 書き込みは一時ファイルに書いてから入れ替える(途中で失敗しても前のファイルが壊れない)
- 例外は annotator 自身の作業ファイル: `<名前>.mid` は ⌘S のたびに更新する。project.json は1世代前を .bak に残す
- 元の録音・楽譜・出発点の MIDI はプロジェクトに複製して使い、元のファイルは書き換えない

## 開く

### 対応する形式

- 録音: WAV、FLAC、MP3、M4A、AAC、OGG、Opus、AIFF。WAV 以外と PCM 以外の WAV は ffmpeg で PCM 24bit の WAV に変換する
  (`brew install ffmpeg` が要る。標本化周波数・チャンネル数・音量は元のまま)
- 楽譜: .musicxml / .xml / 圧縮された .mxl(music21 と verovio が必要。なければ楽譜なしで動く)
- 出発点の MIDI: .mid / .midi

### 同じ録音の判定

元の録音の情報(パス・大きさ・更新時刻・SHA-1・変換したか)は source.json に残す。同じ録音(SHA-1 が同じ)を読み込むと、
既存のプロジェクトが開く。同じ録音でも、別の MIDI を出発点にすると別のプロジェクトになる。

### 開く画面とファイルの選択

- 一覧は新しく触った順(project.json・model.npz・audio.wav の更新時刻の最大)。印は 保存あり・楽譜あり・MIDI から・採譜中・失敗
- 「選ぶ…」の一覧は `--dir` のフォルダから始まり、最後に開いたフォルダを覚える(ブラウザの localStorage)。
  選ぼうとしている種類(録音・楽譜・MIDI)のファイルだけが選べ、ほかは薄く出る。隠しファイルは出さない
- 録音には、パス・大きさ・更新時刻が source.json と一致するプロジェクトの名前を付ける(SHA-1 は計算しない)。
  それを選ぶと、そのプロジェクトを開くかを確かめる
- 「このコンピュータから録音を送る…」はブラウザから録音を送る(元の場所が分からないので、書き出しの既定はプロジェクトのフォルダになる)

### 出発点の MIDI

採譜モデルの音符の代わりに、その MIDI の音符・ペダルを最初の状態にする(別の採譜ソフトの結果や、Disklavier で同時に記録した
MIDI を直すとき)。モデルは裏で実行し(再調整・見落としの候補・ずれの推定に使う)、採譜が終わってから開く。
候補は、モデルの音符と見落としの候補のうち出発点の音と重ならないもの。

録音と MIDI の時刻のずれ(MIDI の時刻 - 録音の時刻。PEDB の同時記録では +30〜60ms)を推定して見せるので、補正するかを選ぶ
(補正すると音符とペダルをずらす。保存した後は変えられない)。

- 推定: ずれを ±200ms で 1ms 刻みに動かして、同じ音高のモデルの音が ±20ms にある MIDI の音の数が最大になる所を探し、
  そこで対応の取れた音の差の中央値を取る(モデルの音符の発音時刻は回帰の出力から求めた 10ms より細かい値なので、
  フレームの補間は要らない)。コードは `annotator/start.py`
- 確からしさ: 対応の取れた音の割合(ずらさないときの割合も)と、差の四分位範囲
- PEDB の bac-inv001-o-p1 の先頭 15 秒では +31ms(81 音すべて対応、四分位範囲 2.7ms。reg_onset_output との相互相関の最大も
  +31ms)、補正後のモデルの音との差は中央値 1.4ms

## 採譜

`piano_transcribe/kong.py`(Kong らの高解像度ピアノ採譜モデル)。`transcribe_to_midi.py --method kong` と同じモデル。
発音のしきい値はモデルの既定 0.3、見落としの候補は 0.1(`CAND_THRESHOLD`)。フレームごとの出力も model.npz に残し、
再調整・見落としの候補・しきい値だけの採譜し直しに使う。初回はモデルの読み込みに約1分、採譜は録音の長さの約1/3の時間。

## 再生

録音と MIDI の合成音(簡単な合成音。ペダルは再生に反映しない)を、録音 / MIDI / 両方で、音量のつまみの比で鳴らす。

## 修正

### 音符とペダル

- 音符: ダブルクリックで追加、Delete で削除、ドラッグで移動(上下で音高)、右端で長さ、↑↓ で音高、←→ で時刻 ±10ms
- 見落としの候補: モデルがしきい値未満で落とした音を点線で示す(ダブルクリックか Enter で受け入れ、Delete で却下)
- ペダル(波形の下の帯): 空いた所をダブルクリックで区間を追加(0.5 秒)、ドラッグで移動、両端のドラッグで伸縮、Delete で削除
  (重なった区間は1つにまとまる)。直したペダルは保存する MIDI(CC64)に入る

### 再調整(R / Shift+R)

その音高・その時刻の近くで、録音に対するモデルの出力から発音時刻・ベロシティ・離鍵を決め直す(`piano_transcribe/refine.py`。
発音の山を ±80ms で探す)。ベロシティは方法 A(モデルの出力をその位置で読む)。録音に手がかりがない音は赤い点線になり、
指定した時刻のまま残る。発音時刻の確認で確かめた音は、再調整しても発音時刻を動かさない。

「ペダルを再調整」(ペダルを選んで R)は、選んだ区間の両端を、モデルのペダルの出力(pedal_frame_output)が 0.5 を横切る時刻の
うち ±150ms で最も近いものに合わせる(モデルの出力がないプロジェクトではボタンを出さない)。

### 発音時刻の確認(T)

ピアノロールか違いの一覧で選んだ1音の発音の前後(既定は前後 0.4 秒)を、拡大した録音の波形・スペクトログラム(選んだ音の
第1〜8倍音の位置に横の点線)で示す(`piano_transcribe/onset_check.py`)。

- 縦線: 今の発音時刻(太線)、近くのほかの音の発音時刻(細線、音名つき)、手法ごとの候補時刻(色つきの破線。凡例に今の時刻との差)
  - 1 倍音の帯域の増え方(partial_flux、実録音で最も正確)
  - 2 採譜モデルの発音の山(kong_peak)
  - 3 全帯域の増え方(broadband_flux、候補は多いが粗い)
- 直す: 欄の中をクリックした位置を発音時刻にする(候補の線の近くならその候補の時刻)。凡例か 1〜3 で候補を選ぶ。
  欄に焦点があるときは ← → で ±1ms、Shift 付きで ±10ms。離鍵は動かさない(離鍵より後にはできない)。
  Enter で「今のままでよい」。「判定できない」(評価から除く)の印も付けられる。直した操作は元に戻す / やり直しの履歴に入る
- 移る: . / , で並びの次 / 前の音へ。並びは すべての音(時刻順)/ 人が追加・修正した音 / 録音に手がかりのなかった音 /
  楽譜との違いのある音 / 未確認の音だけ(確認した音・判定できない音を飛ばす)
- 聴く: 直前 0.5 秒 / ここから 0.5 秒 / 表示範囲。録音だけか、録音 + その音の合成音。再生位置は欄の中の線
- 表示: + / -(Ctrl/⌘+ホイール)で拡大縮小(最も拡大して前後 20ms)、0 で既定の幅、Shift+ホイールで左右。波形の縦の倍率を変えられる

確認の記録は project.json の `onset_checks`(形は `src/piano_transcribe/onset_eval.py`)。音符の ID ごとに:
before(確認前の時刻)、after(確認後の時刻)、candidates(手法ごとの候補時刻)、info(候補を計算したときの探す範囲 search など)、
unclear(判定できない)、how(確認の方法)、checked_at(日時)。保存のときにサーバーが pitch・vel(その音の音高・ベロシティ)と
audio_sha1(録音の識別。source.json の SHA-1)を補う。音を削除すると、その確認も消える(サーバーも、保存する音符にない ID の
確認を落とす)。

確認の後にピアノロールで発音時刻を動かした音(ドラッグ・矢印・再調整など)は「確認の後に動いた」になり、未確認と同じに扱う
(「未確認の音だけ」の並びに入る)。保存のときに after を今の時刻にそろえ、`moved_after_check: true` と、欄で確かめた時刻
`checked_after` を残す。評価からは除く。欄で確認し直すと印は消え、確かめた時刻に戻しても消える。
確認を外さないのは、確認した事実・確認前の時刻・候補を残し、動かした件数も数えられるようにするため。
after が常に保存した MIDI の時刻と一致するので、読む側は音符と突き合わせなくてよい。

## 楽譜との照合と判定

楽譜を指定すると、楽譜と照合した違い(抜け・余分・弾き間違い・リズム)が左に並ぶ。違いを選ぶと、ピアノロール・録音波形・
元の楽譜・MIDI から書き起こした楽譜がその箇所に移る。違いごとに判定する:
提案を当てはめる(A: 採譜の誤りとして MIDI を直す)/ 演奏どおり(O)/ 不明(U)。J / K で次・前へ。
提案には録音の手がかりや検証での正しさが付く。編集のたびに少し待ってから照合し直す(「自動」で切り替え)。
楽譜の小節をクリックするとその時刻へ移り、再生中は楽譜が追従する。
楽譜を指定し直すときは、前の楽譜と違えば差し替えるかを確かめる。

### 提案を自動で当てはめない理由

`scripts/transcribe/eval_score_autofix.py`(PEDB、採譜モデルの出力、調整に使っていない曲)での正しさ:
楽譜にあって MIDI にない音を、録音の手がかり(発音の出力 0.1 以上)があるときに足す規則は 73%
(弾かれていなかった音を補ってしまう)。楽譜にない音を消す規則は、倍音 91%・再検出 88%・その他 79%。
どれも黙って直せる水準ではないので、根拠つきの提案として人が判定する。

## 保存

- ⌘/Ctrl+S: project.json(1世代前は .bak)と `<名前>.mid` を書く。別の画面(タブ)で先に保存されていたら、
  上書きするか、やめて読み直すかを確かめる(load の応答の saved_mtime を save の base_mtime として送り返して比べる)
- 自動保存: 編集から5秒、操作がなければ project.json だけを書く(MIDI と .bak は作らない)。見出しに「自動保存済み 12:34」/
  「保存していない変更」/「MIDI は未保存」。別の画面で保存されていれば自動保存を止め、⌘S で再開する
- 「楽譜と比べる ↗」は score_viewer(`--viewer-url`)を新しいタブで開き、最後に ⌘S で保存した MIDI と楽譜を
  `?score=file:<絶対パス>&perf=file:<絶対パス>` で渡す(保存済みで楽譜があるときだけ押せる)

## 書き出し

「書き出す ▾」の3つは、今の画面の状態(保存していない変更を含む)を書き出す。project.json は保存しない。

| | 既定の書き出し先 | 拡張子 | 記録(meta.json) |
|---|---|---|---|
| MIDI… | 元の録音の隣の `<録音の名前>_annotated.mid` | .mid / .midi でなければ .mid を付ける | exports |
| 合成音源(WAV)… | 元の録音の隣の `<録音の名前>_annotated_mix.wav` | .wav を付ける | mix_exports |
| 共有用 HTML… | 元の録音の隣の `<録音の名前>_annotated_view.html` | .html / .htm でなければ .html を付ける | view_exports |

- 既定は、前回の書き出し先 > 元の録音の隣 > (元の場所が分からない・なくなったとき)プロジェクトのフォルダの
  `<名前>_annotated.mid` / `<名前>_annotated_mix.wav` / `<名前>_annotated_view.html`
- フォルダがなければ作らずにエラー(400)。同名のファイルがあれば「別名で書き出す / 上書き / 選び直す」を確かめる
  (「上書き」は、このアプリが前に書き出したファイルのときだけ出る)
- 合成音源: 画面の再生と同じ音を、録音・MIDI の音量のつまみの比のまま重ねた WAV(16bit、長さと標本化周波数は録音と同じ)。
  合成はブラウザの中(OfflineAudioContext)で行い、進み具合を出す(10分の録音で約1分)。重ねて振幅が 1 を超えるときは全体を小さくする
- 共有用 HTML: 見るだけの1枚の HTML(外部のファイル・CDN を参照しない。サーバーなしで開ける)。中身は、修正後のピアノロール
  (音符・ペダル。拡大縮小・横にずらす・目盛りから再生)、違いの一覧と判定、楽譜があれば元の楽譜と MIDI から書き起こした楽譜の SVG
  (今の音符で照合し直して作る)、発音時刻の確認の件数、meta.json の主な項目(パスは入れない)。
  録音の埋め込みは任意(既定は埋め込まない)。埋め込むと ffmpeg があれば mp3(128k)、なければ WAV のまま(約 1.33 倍の大きさ)。
  確認の画面に、録音された人の同意・著作権・研究用データの再配布の注意を出す。
  画面は `static/view.html` + `static/view.js` を `view.py` が1枚に組み立てる(編集の画面 app.js はサーバーへの fetch が前提なので
  再利用せず、見るための小さな JS を別に持つ)

## 採譜し直す

発音のしきい値(既定 0.3。下げると弱い音も音符になる)・見落としの候補のしきい値(既定 0.1)・デバイス(cpu / mps / cuda の
うち使えるもの)を変えて採譜し直す。デバイスを変えなければ、model.npz のフレームごとの出力から、しきい値だけで決め直す
(採譜モデルを走らせないので数秒。float16 で残した出力でも、同じしきい値なら発音時刻の差は 0.1ms 未満)。

未保存の変更があれば先に「保存してから続ける / 保存せずに続ける / やめる」を、保存してある修正があれば
「修正を残す / 修正を捨てる / やめる」を選ぶ。前の model.npz と project.json は .bak に残る。
修正を残すときの規則(`src/piano_transcribe/annotator/retranscribe.py`):

- 人が足した音・楽譜の提案で足した音・受け入れた候補・修正したモデルの音(動かした・音高や長さやベロシティを変えた・
  再調整した・発音時刻を確認した音)はそのまま残し、モデルの出力のままの音だけを新しい結果に入れ替える
- 残す音の id は新しい結果に合わせて付け直す: 元の位置(同じ音高・発音 ±50ms)に新しいモデルの音があればその m<番号>、
  新しい候補にあれば c<番号>、どちらにもなければ u<番号>(人が足した音は元の id のまま)。前の id は prev_id に残る
- 削除した音・却下した候補は、新しい結果の同じ音高・発音 ±50ms の音も削除・却下する
- 違いの判定のうち余分な音(extra:<音符の id>)と発音時刻の確認は、新しい id に付け直す。
  人が変えていないペダルは新しい結果に入れ替える

## meta.json

処理条件と修正の件数の記録。項目ごとに更新し、互いを消さない。数え方は `src/piano_transcribe/annotator/edits.py`。
画面右の「音の数」の欄に主なものが出る。

- `transcription`(採譜のとき): 日時、録音の長さ、採譜にかかった時間、採譜モデルの重みのファイル名と大きさ、デバイス、
  発音のしきい値(model_threshold、cand_threshold)、Python・numpy・torch の版(分からなければ null)、音と候補の数、
  モデルの出力から決め直したか(reused_output)。採譜し直すと、前の `transcription` は `transcription_history` の末尾に積まれ、
  新しい `transcription` の `retranscribe` に引き継ぎの件数(残した音・引き継いだ削除・付け直せずに捨てた判定など)が入る
- `edits`(保存のとき。保存するたびに数え直す): 保存する音符とモデルの出力を比べた件数(MIDI を出発点にしたプロジェクトでは、
  出発点の音(ずれの補正の後)と比べ、`base: "start"` が付く)。notes、added、deleted、moved(発音が 1ms 超動いた)、
  pitch_changed、length_changed(長さが 1ms 超変わった)、accepted / rejected / remaining_candidates、refined、
  no_evidence(手がかりのなかった音)、judgments(違いの種類 × 判定の件数)、onset_checks
- `onset_eval`(保存のとき): 発音時刻の確認の件数(checks、unclear、moved_after_check、used 評価に使えるもの)と、
  手法ごと(model / kong_peak / partial_flux / broadband_flux)の 候補 − 人の時刻 の中央値 median_ms(符号つき。負なら候補が早い)・
  絶対値の中央値 abs_median_ms・候補のある数 n・候補なしの数 missing
- `start`(MIDI を出発点にしたときだけ): 元の MIDI のパス・大きさ・更新時刻・SHA-1、音とペダルの数(n_notes・n_pedal)、
  ずれの推定 `estimate` {lag(秒)、matched、matched_at_zero、n_notes、n_matched、spread_ms、method}、
  補正したずれ `applied_lag`(補正しないなら 0、選ぶ前は null)
- `exports` / `mix_exports` / `view_exports`(書き出すたびに足す配列): MIDI は `{path, at, notes}`、合成音源は
  `{path, at, seconds, sr}`、共有用 HTML は `{path, at, notes, bytes, audio}`(audio は埋め込んだ録音の形式 mp3 / wav、なければ null)。
  最後のものが次の既定の書き出し先

## API

| 要求 | 中身 |
|---|---|
| `GET /api/projects` | プロジェクトの一覧 `[{name, ready, saved, score, start, source, mtime, state?}]` |
| `GET /api/browse?dir=...` | フォルダの中身(フォルダ・録音・楽譜・MIDI) |
| `POST /api/open` | `{path, score, midi, overwrite}` 録音のパスから作る |
| `POST /api/upload?name=...` | 本文は録音のバイト列 |
| `GET /api/projects/<名前>` | 読み込み(音符・ペダル・保存した状態・既定の書き出し先など) |
| `GET /api/projects/<名前>/status` | 採譜の進み具合 |
| `POST /api/projects/<名前>/save` | `{notes, pedal, ..., base_mtime, auto, overwrite}` |
| `POST /api/projects/<名前>/score` | `{path, overwrite}` か、本文に MusicXML(`?name=...&overwrite=1`) |
| `POST /api/projects/<名前>/compare` | 楽譜との照合 |
| `POST /api/projects/<名前>/refine` / `refine_pedal` | 再調整 |
| `GET /api/projects/<名前>/spectrogram` / `POST .../onset_candidates` | 発音時刻の確認 |
| `POST /api/projects/<名前>/start_lag` | `{apply}` 出発点の MIDI のずれを補正するか |
| `POST /api/projects/<名前>/export` | `{path, notes, pedal, overwrite \| rename}` |
| `POST /api/projects/<名前>/export_mix?path=<パス>[&overwrite=1 \| &rename=<別名>]` | 本文は WAV のバイト列 |
| `POST /api/projects/<名前>/export_view` | `{path, notes, pedal, judgments, onset_checks, include_audio, dirty, overwrite \| rename}` |
| `POST /api/projects/<名前>/retranscribe` | `{onset_threshold, cand_threshold, device, keep}` |

## 発音時刻の候補の手法の評価

画面の「発音時刻の確認」で人が確かめた時刻を正解として、候補の手法を比べる。

1. 録音ごとにプロジェクトを作り、発音時刻の確認の欄で音を確かめる(並びは「すべての音」か「未確認の音だけ」で順に。
   はっきりしない音は「判定できない」にする)。いろいろな強さ・音域の音を含め、1録音あたり数十音以上
2. 保存すると、meta.json の `onset_eval` にその録音の手法ごとの差の中央値が入る
3. 複数の録音をまとめて集計する:
   ```sh
   python3 scripts/transcribe/eval_onset_methods.py --projects output/annotator            # --projects の下のすべて
   python3 scripts/transcribe/eval_onset_methods.py --projects output/annotator 名前1 名前2 --out output/onset_methods.csv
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
ずれは partial_flux +7.1ms、broadband_flux +12.2ms(手法ごとに違う)
