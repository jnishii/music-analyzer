# 楽曲分析アプリの仕様

楽譜(MusicXML)だけで和声・調・終止・句を推定・比較・修正するアプリ(src/score_analysis/app、scripts/score/analysis_app.py、make analysis、ポート 8767)。
3つのアプリの役割の分担は docs/development/plan.md の「3つのアプリへの分離」。推定の方法と評価は [evaluation.md](evaluation.md)・[methods.md](methods.md)。

## 見る(T39)

手法ごとの結果は、楽曲分析アプリ(`scripts/score/analysis_app.py`、`make analysis`、`src/score_analysis/app/`)で楽譜ごとに
ページの楽譜に重ねて見られる。依存は music_io と score_analysis と verovio だけ。帯の上で直せる(T41。下の「直す」)。

起動のオプション: `--port 8767 --host --no-open --browser`(annotator と同じ)、`--data`(PEDB)、`--dir`(「選ぶ…」の起点)、
`--analysis`(分析の TSV。既定 output/score_analysis)、`--methods`(手法ごとの結果。既定 `<analysis>/methods`)、`--expert`(専門家の注釈)。
Host ヘッダが localhost・IP 以外の要求は 403。書くのは分析の TSV だけ(T41)。

推定の並び(「表示」と「比べる」で選ぶ。最初は先頭):

| ID | 中身 | 並び |
|---|---|---|
| file | 分析の TSV(`<analysis>/<楽譜名>.harmony.tsv`。人が直したもの / 専門家の注釈から作ったもの / 自動の出力を中身で見分ける) | 人が直したものは先頭、ほかは専門家の次 |
| expert | 専門家の注釈(expert.py)。分析の TSV が注釈から作ったものなら同じなので出さない | 2 番目 |
| auto | 自作の自動分析(その場で求める) | file の後 |
| method:<名前> | `<methods>/<名前>/<楽譜名>.harmony.tsv` | 最後 |

- 楽譜: PEDB の演奏フォルダの `*.xml`(同じファイル名は演奏名の順で最初のものだけ。分析の TSV の名前が楽譜のファイル名で決まるため)か、
  `--dir` から選ぶ MusicXML(.xml / .musicxml / .mxl)
- 手法の TSV の「# 推定しないもの:」は表示しない(調・和声は灰色の帯、句は補わない)。句の列のない古い TSV は句だけ自動分析で補う
- 比べる: 調・ローマ数字(文字列)の違う所を赤い背景、片方だけの終止(種類も見る)・句の頭を赤い印(annotator の T36 と同じ)。
  片方が推定しないものは比べない。右の一覧から違う所へ移れる
- 精度の表: 専門家の注釈のある曲で、推定ごとに `compare_methods.py` の evaluate と同じ数え方。DEV の曲には注記。
  計算は起動スクリプトが compare_methods を読み込んでサーバーに渡す(src のパッケージから scripts は読まない)
- 楽譜の上の位置: Verovio の SVG(音符に `id="n-<音符ID>"`、段の間 spacingSystem 26)。楽譜の音の始まりは符頭の左端、
  音のない位置は小節の中で比例させる。段をまたぐ和音は段ごとに分け、段の最初の小節の頭で終わる和音は前の段の右端まで。
  小節は MusicXML と描画の `g.measure` を順番で対応させる(PEDB の 61 楽譜で数が一致)。描画はプロセスで 1 本のスレッド
- 鳴らす: 楽譜の音をブラウザの合成音で(装飾音は 1/16 拍)。テンポは楽譜の最初の `<sound tempo>` か 80。スペースで選んだ位置から、
  Enter で選んだ和音だけ、Esc で止める、← → で前後の和音
- API: `GET /api/scores`、`/api/browse?dir=`、`/api/render?score=`(SVG)、`/api/analysis?score=&source=&compare=`
  (sources・data・compare_data・measures・onsets・notes・tempo)、`/api/accuracy?score=`。楽譜の指定は `pedb:<演奏名>` か `file:<パス>`。
  `data.segs` の行(q・key・roman・function・cadence・phrase)は harmony.from_rows の行にできる(T41 の修正はこの形で TSV に書く)

## 直す(T41)

楽曲分析の結果の正本は、楽譜ごとの分析の TSV(`<analysis>/<楽譜名>.harmony.tsv`)。楽曲分析アプリの帯の上で直すと、ここに書く。

- 操作: 帯の和音(か楽譜)をクリックして選び、右の「直す」で 調・和音(ローマ数字)・機能(空なら和音と調から決める)・終止
  (PAC IAC HC DC EC PC)・句の頭を変える。「ここで区切る」「ここから句」は帯・楽譜をクリックした位置(最も近い音の始まりか小節の頭)で
  和音を 2 つに分ける。「前とつなぐ」は選んだ和音の頭の区切りを消す(前の和音の値になる)。調か和音を変えると機能は空(自動)に戻す
- 元にする推定: 表示している推定(人の修正がない楽譜なら、専門家・自動・手法のどれでも)を元に直し始められる。書いた後は表示が
  「分析の TSV(人が直した)」に変わり、比べる推定を選んでいなければ元にした推定と比べる(違う所・精度の表もすぐ更新)。
  調・和声を推定しない手法は元にできない
- 書き方: 人が直したファイル(auto-sha1 なし。`harmony.write` の自動分析では上書きされない)。頭に `# 元にした推定:`
  (以後の修正でも引き継ぐ)、`# 楽譜:`、`# 楽曲分析アプリで修正:`(日時)、専門家の注釈を元にしたなら `# expert:` を書く。
  行は bar・beat(小節番号が重複する楽譜では pos だけ)
- 上書きしない約束(music_io/files.py): ほかの推定を元に直すとき、TSV がすでにあれば(中身を問わず)確かめる。分析の TSV を
  直すとき、読み込んだ後に別の所で書かれていれば(更新時刻が違えば)確かめる。どちらも 409 で、画面で「置き換える / やめる」を選ぶ
  (やめると読み直す)。書くたびに 1 世代前を `.bak` に残す
- 値の検査: 調(大文字=長調、小文字=短調)、ローマ数字(`analysis_tsv.roman_ok`: 変化記号 + 度数 + o ø + M + 転回 7 6 64 65 43 42 2 +
  /調。It Fr Ger と N も。% は ø として読む。自動分析と専門家の注釈の書き方はすべて読める)、機能、終止。読めなければ書かずに
  小節・拍と値を知らせ(400)、入れた値に赤い枠を付けて残す
- 取り消し・やり直し: ↶ ↷ か ⌘Z・⌘⇧Z(画面を開いている間だけ。前の行の並びを送り直すので、取り消しも 1 回の書き込みで .bak が更新される)。
  表示する推定や楽譜を変えると履歴は消える。最初の修正の取り消しは元にした推定の中身を人が直したファイルとして書く
  (TSV を消すわけではない。前にあった TSV は .bak)
- API: `POST /api/analysis` 本文 `{score, rows, source(元にした推定), compare, base_mtime, overwrite}`。応答は GET と同じ形
  (表示は file)。GET の応答の `file_mtime` が base_mtime に使う TSV の更新時刻
