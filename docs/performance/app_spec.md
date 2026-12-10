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
| `--tables` | output/note_tables/notes | 音符ごとの表の CSV(重ね描き・分析の画面。make_note_tables.py の出力。T43) |
| `--perf-idyom` | output/performance_analysis/idyom | T52 の演奏の IDyOM の結果(演奏のリズムの IC・回帰の結果 regress.json。T43) |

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

画面は 3 つのタブ(タイムライン・重ね描き・分析。T43)。「重ね描き」「分析」は PEDB の同じ曲の演奏を集めて見る画面で、下の節。
以下はタイムライン。annotator に近い横のタイムライン(時刻が横軸)。上から次の段が並ぶ。各段は上のツールバーの「表示」で出し入れできる(1段の楽譜・和声・句・グラフ)。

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
4. **グラフ**(T43): 見出しのチェックで段を出し入れする(既定は局所テンポだけ。段は縦にスクロールできる)。横軸はロールと同じ時刻(点は実際の発音の時刻)
   - 局所テンポ(BPM): 線。出来事ごとの値(note_table・tempo.py)
   - ずれ(点): 音ごとの timing_dev_ms(+ は予測より遅い)。強さ(点): 音ごとの velocity_z。点の色は役割(旋律 = melody の列、上段の伴奏、下段)
   - 音の間の伸び縮み: 出来事ごとの 100 × ln(直前の出来事からの演奏の間隔 ÷(楽譜の間隔 × その出来事の局所テンポの 1 拍の長さ))。局所テンポ
     (前後 4 拍の平滑化)を除いた間の取り方で、+ はそこで間が局所テンポより長い。T52 の ioi_stretch_local と同じ定義を出来事ごとにしたもの
     (note_table.ioi_stretch。最初と最後の出来事は含めない。表の列にはせず、列から求める)
   - IDyOM の IC: 系列を選んで重ねる。楽譜の旋律・バス・和声(実線と丸。note_table の idyom_* と同じ)、T52 の演奏のリズム(破線と四角。演奏の発音間隔の比の段階の IC、
     ほかの曲の演奏で学習した LTM)、楽譜のリズム(点線。同じ出来事を楽譜の時刻で作ったもの)。旋律・バスの 2 本ずつ。結果がない系列は選べず、理由を段の見出しの横に出す
     (楽譜の IC は `--idyom`、演奏のリズムは `--perf-idyom` の `<演奏名>.<旋律|バス>_rhythm_<perf|score>_ltm.tsv`。PEDB のバッハの演奏だけ)
   - 点にマウスを重ねるとその音の説明(予測・実際・ずれ・伸び縮み・和音)を下の行に出し、押すとロールとその音を選ぶ。点のない所を押すと再生位置を移す

## 重ね描き(T43)

同じ曲の複数の演奏を、**楽譜の位置(四分音符の拍)を横軸**にして重ねる別の画面(「重ね描き」のタブ)。上の「曲」で選ぶ(PEDB の演奏名 `<曲>-<解釈>-<奏者>` で同じ曲を集める。
タイムラインを開いていたときはその演奏の曲が既定)。URL は `?view=overlay&piece=<曲>`。データは**音符ごとの表の CSV と IDyOM の結果を読むだけ**(`--tables`)

- 4 段: 局所テンポ(BPM か、その演奏の中央値に対する相対)・音の間の伸び縮み・ずれ(出来事内の timing_dev の平均)・強さ(出来事内の velocity_z の平均)。
  ずれ・強さは「全部の音の平均」か「旋律の音だけ」を選べる。上に小節番号・終止の種類。小節線・終止(赤)・句の頭(破線)を各段に出す(「楽譜の構造」)
- 色 = 奏者(p1 青・p2 橙)、線の種類 = 解釈(o 実線・s 破線・a 点線ほか)。演奏ごとのチェックで外す。「個々の演奏」で線を出し入れ。
  「平均と帯」: 表示している演奏の平均(太い黒線)と標準偏差の帯(2 演奏以上ある拍)
- 楽譜の版: PEDB は同じ曲でも演奏ごとの楽譜が違うことがある。いちばん多い版を基準にし、音符 ID・拍・音高が基準と合わない音は除く。画面の上に版の数と除いた音の数を出す
- 操作: ホイールで横にずらす、⌘/Ctrl + ホイールで拡大縮小、ドラッグで動かす、「全体」。マウスを重ねた拍の各演奏の値と平均 ± 標準偏差を下の行に出す

## 分析(T43)

「分析」のタブ。範囲は**今開いている曲(その曲の全演奏)**。全曲の集計は [deviation_analysis.md](deviation_analysis.md)(scripts/performance/analyze_deviation.py)で、この画面には出さない。URL は `?view=analysis&piece=<曲>`

- 位置ごとの集計: 「区分」× 「指標」の箱ひげを、区分の中で演奏ごとに並べる(色 = 奏者、枠の線 = 解釈)。箱 = 第 1〜3 四分位、線 = 中央値、◆ = 平均、
  ひげ = 1.5 × 四分位範囲の内側、n は区分の中の数(音。伸び縮み・局所テンポは出来事)
  - 区分: 終止のまわり(遠い・前8・前4・前2・前1・到着・後1・後2・後4。deviation_analysis.md の区分。曲末の終止とその 8 拍前は除く)・
    句(句の頭・句の終わりの手前(次の句の頭の 1 拍以内)・句の中)・小節と拍(小節の頭・拍の頭・拍の裏。四分音符で数える近似)・
    和音の中の位置(最高音・内声・最低音・単音)・和声の機能(T・S・D)。終止・句・機能は note_table の列(自動分析か人が直した分析で、人が確かめる前提)
  - 指標: 音の間の伸び縮み・局所テンポ(相対)・ずれ timing_dev・強さ velocity_z
- IDyOM との関係: 流れ(旋律・バス)・横軸(IC かエントロピー)・縦軸(ずれ・伸び縮み・強さ)。左に楽譜の IC とこの曲の演奏の音ごとの値の散布図(色 = 奏者、
  黒線は単純な最小二乗の目安で、演奏・位置・音価は考慮しない)、右に **T52 の回帰の係数**(`<--perf-idyom>/regress.json`。位置・音価・演奏の固定効果を入れた版か入れない版。
  全体と曲ごとの係数と 95% 区間。橙が今の曲)。散布図は楽譜の IC のある曲(T54 のバッハの 5 曲)だけ、係数は regress.json があるときだけ出し、
  なければ理由を出す。画面で回帰はやり直さない(`scripts/performance/idyom_performance.py regress` が regress.json を `--out` にも書く)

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
| `/api/pieces` | 曲ごとの PEDB の演奏 `{曲: [{name, player, interp, table}]}`(table = 音符ごとの CSV の有無)と tables・perf_idyom の場所(T43) |
| `/api/overlay?piece=` | 重ね描きのデータ: ref(基準の楽譜)・beats・performances(name・player・interp・version・n_notes・n_events・excluded と、拍ごとの配列 tempo・tempo_rel・stretch・dev・dev_m・vz・vz_m)・bars・cadences・phrases・versions・excluded(表がなければ 400) |
| `/api/analysis?piece=` | 分析のデータ: groups(区分と区分名)・stats(区分の群 → 指標 → 区分 → 演奏 → 箱ひげの数)・performances・idyom(available・reason・points(旋律・バスごとの [IC, ずれ, 強さ, 伸び縮み, 演奏の番号, 拍, エントロピー])・models・regress) |

`/api/performance` の応答: name・desc・score・score_name・audio(有無)・duration・
notes(演奏の音: on・off・pitch・vel・sid(対応した楽譜音の ID)・status・err)・
score_notes(楽譜の音: id・q・bar・pitch・staff・dur・pred・status・on・off・vel・vz・dev・tempo・stretch(T43。音の間の伸び縮み)・melody・role・ornament と、
分析があれば key・roman・function・phrase)・tempo([拍, 予測の時刻, BPM] の列)・measures(n・q・len・t0・t1)・
harmony(segs・phrases・source・path・expert・has_phrases。なければ null)と harmony_reason・harmony_path・
idyom(available・dir・set・streams・harmony_stream・meta。T50。score_notes の idyom は {melody|bass|harmony: [IC, エントロピー]} で、結果がなければ {})・perf_idyom(T43。available・dir・series: {<旋律|バス>_rhythm_<perf|score>: {label, pts: [[音符 ID, IC]]}}。なければ available が false)・summary・strip_svg・seconds。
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
- 重ね描き・分析の表は output/note_tables/notes の CSV(人が直した和声・句の TSV を反映するには表を作り直す)。箱ひげは n が小さい区分で当てにならない。分析の範囲は今の曲だけ
- 1段の楽譜は annotator と同じく、遅い曲・大きな拡大で詰まる
- 画面の JS は annotator から写したもの(全体の状態と編集に結びついているため。共有はしていない)。サーバー側の render_strip と
  RENDER_THREAD だけ alignment/notation.py に移して共有している(T42)
