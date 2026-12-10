# 演奏の分析アプリの仕様

楽譜上の情報(和声・句など)が演奏表現にどう反映されているかを見るアプリ(src/performance_analysis/app、scripts/performance/performance_app.py、
make performance)。**演奏のデータは直さない(読むだけで、何も書かない)**。3つのアプリの役割の分担は docs/development/plan.md の
「3つのアプリへの分離」。概要は [overview.md](overview.md)、各手法の評価は [local_tempo_evaluation.md](local_tempo_evaluation.md)・
[alignment_evaluation.md](alignment_evaluation.md)・[deviation_analysis.md](deviation_analysis.md)。

## 起動とオプション

```sh
python3 scripts/performance/performance_app.py   # 起動するとブラウザで http://127.0.0.1:8768/ が開く(make performance でも同じ)
```

| オプション | 既定 | 内容 |
|---|---|---|
| `--port` | 8768 | ポート |
| `--host` | 127.0.0.1 | 待ち受けるホスト |
| `--no-open` | | ブラウザを自動で開かない |
| `--browser` | | 開くブラウザの名前(webbrowser が知っているもの。例: safari, chrome) |
| `--data` | 環境変数 PEDB_DIR か リポジトリ直下の data | PEDB のフォルダ |
| `--projects` | output/annotator | annotator のプロジェクトの場所 |
| `--analysis` | output/score_analysis | 楽曲分析の TSV の置き場所 |
| `--idyom` | `<analysis>/idyom` | IDyOM の結果の置き場所(`<組>/<楽譜のファイル名>.<流れ>.tsv`。T50) |

- 依存は music_io・alignment・performance_analysis と verovio(1段の楽譜)。採譜のコード(piano_transcribe)には依存しない
- 局所テンポの窓(half_beats)と方式(tempo_method)はサーバーの内部の既定(4 拍・adaptive)で、起動のオプションにはない
- Host ヘッダが localhost・IP・`--host` の名前以外の要求は 403(DNS リバインディング対策、music_io/webutil.py)。外部に公開しない前提
- ポート 8768。楽曲分析アプリ(8767)・annotator(8765)・score_viewer(8766)と別なので同時に起動できる
- 画面のデータは最近の 4 件までキャッシュする。鍵は演奏の指定・元のファイルの更新時刻・分析の TSV と IDyOM の結果の更新時刻

## 入力: 演奏の選び方

画面上部の「演奏」で選ぶ。選んだ演奏は URL(`?perf=pedb:<演奏名>:match` など)に残る。

| perf の指定 | 内容 | 楽譜の音 | 対応付け |
|---|---|---|---|
| `pedb:<演奏名>:match` | PEDB の人手の対応付け(match ファイル。時刻は同時記録 MIDI) | fmt3x(note_table.analyze と同じ) | 人手(正解) |
| `pedb:<演奏名>:midi` | PEDB の同時記録 MIDI | MusicXML | 自動(align.py) |
| `annotator:<名前>` | annotator のプロジェクトで保存した MIDI(`<名前>.mid`)と、そのプロジェクトの楽譜(score.xml) | MusicXML | 自動 |
| `file` | MIDI・楽譜(MusicXML。.xml .musicxml .mxl)のパスと、録音のパス(任意。.wav .mp3 .m4a .aac .flac .ogg .aif .aiff)を `midi=`・`score=`・`audio=` で渡す | MusicXML | 自動 |

- 選べる演奏(`/api/options`): PEDB は楽譜(xml)があり match か同時記録 MIDI のあるもの。annotator は `<名前>.mid` と score.xml がそろうプロジェクト
- 録音: PEDB の .wav(同時記録 MIDI より約 30〜60ms 早い一定のずれ(CLAUDE.md)があるが補正しない)、プロジェクトの audio.wav、指定した録音
- 楽曲分析: `<--analysis>/<楽譜のファイル名>.harmony.tsv` を `music_io.analysis_tsv.load_existing` で読む(annotator のプロジェクトでは
  楽譜の元の名前 score.xml.name を使う)。**なければ和声・句の帯を出さず、理由を画面に出す。自動推定は走らせない**。読めないときも同様
- 楽譜と演奏の対応付けと表の作り方は note_table の仕組み(読むだけ)。要約の欄には 楽譜の音の数・演奏の音の数・余分・弾かれなかった音・
  音高の誤り・平均テンポ・|timing_dev| の中央値を出す

## 画面

annotator に近い横のタイムライン(時刻が横軸)。上から次の段が並ぶ。各段は上のツールバーの「表示」で出し入れできる(1段の楽譜・和声・句・グラフ)。

1. **1段の楽譜**(verovio)
   - 楽譜の位置を、予測の時刻(下の「予測の発音」)に合わせて横に置く。音符と実際の発音を線で結ぶ(線の色はずれ)
   - 弾かれなかった音は赤、音高の誤りは橙。音符をクリックするとその音へ移る
   - サーバー側は alignment/notation.py の render_strip と、プロセスで 1 本の描画スレッド RENDER_THREAD
     (annotator・score_viewer と共有。Verovio は最初に使ったスレッドでしか正しく動かない)
2. **和声・句の帯**: 局所の調(大文字=長調、小文字=短調。長調は黄、短調は紫の地)・ローマ数字(機能で色分け: T 青系 / S 緑系 / D 橙系)・
   終止(赤い印)・句の頭(帯とロールに破線)。帯の上に出所(人が直した・専門家・自動)と TSV のパスを出す。直せない(楽曲分析アプリで直す)
   **IDyOM の帯**(T50): 和声・句の帯の下。楽譜の音ごとの IC(棒と点と実線、bit)とエントロピー(点線)を、予測の発音の位置(局所テンポの曲線で求めた時刻)に置く。
   流れは「旋律・バス・和声」から選ぶ(結果のあるものだけ)。同じ位置の音(和音など)は 1 つにまとめる。値は note_table の idyom_* の列と同じ
   (旋律・バスはその出来事の音符、和声は chord_d_rel の、その音を含む切り口・和音の値)。結果は楽曲分析アプリの IDyOM のタブと同じファイル
   (`<analysis>/idyom/<組>/<楽譜のファイル名>.<流れ>.tsv`)を**読むだけ**。**なければ帯を出さず、理由を出す**(解析はしない)。ツールバーの「IDyOM」で出し入れ。
   縦軸は流れごとの 0〜IC の最大(切り上げた整数)で、左に流れの名前と最大を出す
3. **MIDI ロール**
   - 楽譜の音ごとに、予測の発音(紫の細い印)と実際の発音(棒)を線で結ぶ
   - 棒の色: 既定は「発音のずれ」 = 実際 − 予測 = note_table の timing_dev_ms(青 = 早い、橙 = 遅い、**±60ms で飽和**)、濃さはベロシティ。
     「色: ベロシティ」にすると velocity_z(**±2 で飽和**)の色になる。「予測の発音」のチェックで予測の印と線を出し入れ
   - 弾かれなかった音は赤い破線の枠、楽譜にない音・装飾の音は灰色の枠
   - 音にマウスを重ねると、予測と実際の発音・ずれ・ベロシティ・局所テンポ・和音を下の行に出す
4. **グラフ**: 今は局所テンポ(BPM)の曲線を 1 本だけ(`graph-kind` の選択肢も 1 つ)。グラフの中身は T43 で検討する

## 予測の発音の求め方

- 楽譜の位置(四分音符)を、note_table.tempo_curve が返す「出来事の時刻に当てた局所テンポの曲線」の点
  (位置・予測の時刻・傾き)で時刻にする。局所テンポ = 60 / 傾き(BPM)。曲線は tempo.py の adaptive(既定。T29)
- 出来事のない位置(弾かれなかった音など)は、曲線の点の間を直線で結んで求める。両端の外は端の傾きで延ばす(data.BeatTime)
- 音の長さは、音の終わりの位置(開始 + 楽譜上の長さ)の予測時刻との差。小節の時刻は小節の頭・終わりの位置を同じ方法で時刻にする
- 実際の発音との差が timing_dev_ms(note_table の列と同じ値)。局所テンポの方式の違い(adaptive と fixed)は
  [local_tempo_evaluation.md](local_tempo_evaluation.md)

## 再生

- 再生・停止はスペース、頭へ戻るは Home(⏮)。再生位置は目盛りのクリックでも移せる- 再生する音: 録音 / MIDI(演奏 MIDI のブラウザの合成音。ペダルは反映しない)/ 両方。録音は /api/audio から読む(録音のある演奏だけ)。
  音量は録音と MIDI で別のスライダー

## 操作

- ホイール: 横に送る(ロールの上では縦)。⌘/Ctrl + ホイール(か + − キー、ツールバーのボタン): 時間の拡大縮小。
  Alt/⌥ + ホイール(ロールの上): 音域。ドラッグで動かす。「全体」「合わせる」で全体・音域を合わせる
- Esc で選んだ音を外す

## API

すべて GET。書き込みはない。

| パス | 内容 |
|---|---|
| `/api/options` | 選べる演奏(pedb: name・match・midi・audio、annotator: name・audio・score)と data_dir・projects |
| `/api/performance?perf=` | 画面のデータ(`perf=file` のときは `midi=`・`score=`・`audio=`)。下の形 |
| `/api/audio?perf=` | 録音のファイル(なければ 400) |

`/api/performance` の応答: name・desc・score・score_name・audio(有無)・duration・
notes(演奏の音: on・off・pitch・vel・sid(対応した楽譜音の ID)・status・err)・
score_notes(楽譜の音: id・q・bar・pitch・staff・dur・pred・status・on・off・vel・vz・dev・tempo・melody・role・ornament と、
分析があれば key・roman・function・phrase)・tempo([拍, 予測の時刻, BPM] の列)・measures(n・q・len・t0・t1)・
harmony(segs・phrases・source・path・expert・has_phrases。なければ null)と harmony_reason・harmony_path・
idyom(available・dir・set・streams・harmony_stream・meta。T50。score_notes の idyom は {melody|bass|harmony: [IC, エントロピー]} で、結果がなければ {})・summary・strip_svg・seconds。
エラーは 400(指定が読めない・ファイルがない)か 500。

## 楽譜と書き起こしの比較(score_viewer)

別のアプリ(scripts/performance/score_viewer.py、`make viewer`、既定のポート 8766)。今のまま残す。演奏の分析アプリとは別で、
楽譜と演奏の「違い」を楽譜の形で見る。

- 起動: `--port 8766 --host --no-open --browser`。楽譜は PEDB の演奏名か MusicXML のパス。演奏は PEDB の人手の対応付け・同時記録 MIDI・
  採譜モデルの出力、annotator で保存した MIDI、MIDI のパス(人手の対応付け以外は楽譜と自動で対応付ける)
- 左に元の楽譜、右に演奏から書き起こした楽譜(元の楽譜の小節・拍子・調を型に、演奏した音を置き直す。弾かれなかった音は休符、
  余分な音は格子に丸めた位置、装飾の実際の音は書かない)
- 違いの色: 赤 = 抜け(元)/ 余分(演奏)、橙 = 弾き間違い、紫 = リズム(その場のテンポで 1/4 拍かつ 80ms 以上のずれ)。
  右の一覧のクリックで両方がその小節へ。種類で絞り込み。スクロールを合わせられる
- annotator の「楽譜と比べる」から `?score=file:<パス>&perf=file:<MIDI のパス>` で開ける(`--viewer-url` で場所を変える)
- 繰り返し記号は展開しない。演奏の楽譜ではスラー・ペダル記号を省く。採譜モデルの出力を使うときの違いには、演奏の違いと採譜の誤りが両方入る
- 使い方の詳細は README の「楽譜と演奏の比較(GUI)」

## 制約

- PEDB の録音と MIDI の 30〜60ms のずれは補正しない。波形とペダルの段はない
- 1段の楽譜は annotator と同じく、遅い曲・大きな拡大で詰まる
- 画面の JS は annotator から写したもの(全体の状態と編集に結びついているため。共有はしていない)。サーバー側の render_strip と
  RENDER_THREAD だけ alignment/notation.py に移して共有している(T42)
