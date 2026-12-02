# CLAUDE.md

このリポジトリで作業するときの前提と経緯。使い方とファイル形式は README.md を参照。

## 目的

1. 楽譜データから、和声進行・楽曲構造・旋律構造を分析する
2. 演奏データ(まずピアノ)から、音と音の間隔(タイミング)と強さの変化を測り、楽譜の表記からのずれを求める
3. 1 と 2 を音符単位で突き合わせ、「楽譜のどこで(終止の前、フレーズの頂点など)ずれが起きやすいか」を分析する

録音(音声)から発音時刻とベロシティを推定してMIDIにする部分も作る。演奏MIDIと楽譜の対応付けも必要。

## 設計の要点

- 3つの部分(録音のMIDI化 / 楽譜の分析 / 楽譜と演奏の対比)は、将来別のリポジトリに分ける可能性がある。
  そのため src/ の下でパッケージを分け、依存の向きを限っている(tests/test_dependencies.py で検査)
  - music_io(共通の入出力) <- alignment(楽譜と演奏の対応付け) <- piano_transcribe / performance_analysis
  - score_analysis(楽譜分析: 和声・構造)は music_io だけに依存し、performance_analysis が使う。採譜は楽譜分析を使わない
  - 「楽譜を手がかりにした採譜」(統合 GUI)は採譜の側(piano_transcribe/annotator)。楽譜分析とは別の工程
  - performance_analysis は採譜のコードに依存せず、MIDI ファイルで受け取る
  - scripts/ も同じ単位(transcribe/, performance/, 今後 score/)に分ける
- 中心のデータ構造は「楽譜の音符1つを1行とする表」(performance_analysis/note_table.py)。楽譜分析の結果も、演奏のずれも、この表の列として足していく
- 処理の流れ: 録音 -> [採譜] -> 演奏MIDI -> [楽譜との対応付け] -> 音符ごとの表 -> [楽譜分析の列を追加] -> 統計分析
- 録音からの推定は「楽譜情報つき」: 楽譜から予測した時刻の近くだけを探す。採譜モデルの下書きを楽譜で補正する形を目指す
- ベロシティは録音環境で絶対値が変わるので、分析では演奏内で標準化した値(velocity_z)を基本にする

## データ

- CrestMusePEDB 2nd edition(リポジトリ直下の `data/`、100演奏・42曲、奏者 p1/p2)。`data` は実際の置き場所へのシンボリックリンク
  (git の管理外)。演奏名のフォルダが直下に並ぶ(例: `data/bac-inv001-o-p1/` に .wav・.mid・.xml・fmt3x・auto_match)。
  スクリプトの既定もここ(music_io/pedb.py。`--data` か環境変数 `PEDB_DIR` で変えられる)
- 登録制の研究用データ。**リポジトリに入れない・公開しない**。出力(output/)も git の管理外
- 演奏名の o/s は「奏者自身の解釈 / 指定された解釈」と思われる。h, a, w, p, f, m などの記号は未確認
- 録音は Disklavier で MIDI と同時記録。WAV は MIDI より約30〜60ms早い一定のずれ(時計のずれは見られない)
- xml は演奏から作ったものではなく楽譜。`*auto_match*.txt` が人手で修正された対応付けの正解

## これまでの結果(2026-11-19)

- 音符ごとの表: 100演奏で作成済み。インヴェンション1番では4演奏とも7小節目(ト長調への終止)と15小節目(イ短調への終止)でテンポが落ちる
- 録音からの推定(scripts/transcribe/eval_transcription.py、全100演奏、詳細は README)
  - 高解像度ピアノ採譜モデル(Kong ら、kong.py)が圧倒的に良い: 音符F1 0.96、発音誤差の中央値 約2ms、
    ベロシティ相関 0.88(絶対値は線形補正が必要、補正後の平均絶対誤差 約6)、ペダルF1 0.88。今後の録音のMIDI化はこれを基本にする
  - Kong の離鍵は「音が止んだ時刻」(ペダルで伸びた音の終わり)。MIDI の離鍵(鍵を離した時刻)とは別物
  - 詳しい評価は docs/kong_evaluation.md。打鍵は中央値 1.8ms、和音内の時間差も相関 0.79。抜けた音は弱い音に集中、
    余分な音の6割は再検出と倍音。ペダルを離していれば離鍵も約10ms。ベロシティは演奏内の相関 0.89、音高を入れた補正で平均絶対誤差 5.2
  - 楽譜情報つきの自作方式(guided.py)は、調整に使った8演奏以外では中央値 約15ms、11演奏で DTW が全体として外れる
  - 組み合わせ(hybrid、guided.assign_draft): Kong の音を guided の予測時刻の近くで楽譜に割り当てる。
    guided の外れをそのまま引き継ぐので、抜けた音の検出には使えない
- 演奏MIDIと楽譜の対応付け(performance_analysis/align.py、詳細は docs/alignment_evaluation.md)
  - 楽譜音の対応の正解率: 同時記録MIDI 99.2%、Kong の出力 98.6%(TEST。ただし TEST を見て DTW を1度直した後。最初は 97.1% / 96.6%)
  - 全自動(録音 -> Kong -> 対応付け -> 表)の表は、人手の match からの表と 局所テンポ 相関 0.999、タイミングのずれ 0.945(中央値 2ms)、
    velocity_z 0.888。音の長さの比だけは使えない(Kong の離鍵)
  - 調整は DEV_PIECES(scripts/performance/eval_alignment.py)の7曲だけ。TEST を見て直すのは避ける
  - match ファイルの装飾の音の主(対応状態 0)の決め方は一定しない。装飾の音のラベルの正解率は 8 割程度
- 既知の問題: note_table の局所テンポは前後4拍の窓で平滑化しているため、曲末の急なリタルダンドに追従できず、最後の数小節のタイミングのずれが過大になる

- 採譜の確認・修正用の GUI(src/piano_transcribe/annotator/、scripts/transcribe/annotator.py)
  - 録音 -> Kong -> 再生(録音と合成音) -> ピアノロールで修正 -> 修正した音を録音に合わせて再調整(refine.py) -> 保存
  - 再調整は Kong のフレームごとの出力(model.npz に保存)の発音の山を ±80ms で探す。見落とされた音を人がだいたいの位置
    (±40ms)に置いた試験では、手がかりのある音は誤差 18ms -> 4.5ms。ただし見落とされた弱い音の多くは
    発音の出力がほぼ 0 で(ノクターンで 48音中35音)、録音からは決め直せない(人の指定どおりに残す)
  - 楽譜は使わない(採譜のパッケージだけに依存)。画面の動作確認はヘッドレス Chrome + DevTools Protocol で行った

- 楽譜と演奏の比較の GUI(performance_analysis/viewer/、notation.py、scripts/performance/score_viewer.py)
  - 浄書は Verovio(MusicXML -> SVG、音符の color 属性がそのまま色になる)、書き起こしの組み立ては music21
  - MusicXML の読み込み(music_io/musicxml.py)は PEDB の 77,732 音のうち 77,720 音で fmt3x と ID・時刻・音高が一致。
    対応付けの精度も fmt3x と同じ(99.28%)。fmt3x のない楽譜でも対応付け・表が使える
  - 音符ID P<パート>-<小節番号>-<小節内の note 要素の通し番号> は MusicXML の note 要素と一対一(全曲で確認)
  - Verovio は最初に使ったスレッドでしか正しく動かない(サーバーでは1本のスレッドで描画する)。
    music21 の converter.parse はキャッシュを返すことがあるので forceSource=True で読む

- 採譜の確認・修正の統合 GUI(piano_transcribe/annotator、2026-11-20)
  - 録音 -> Kong -> 楽譜(MusicXML、任意)と照合 -> 違いごとに根拠つきの提案 -> 人が判定・修正 -> 照合し直し -> 保存
  - 画面: 違いの一覧と判定 / 録音波形 + ピアノロール / 元の楽譜と MIDI から書き起こした楽譜
  - 提案は自動で当てはめない(検証で 73〜91%、README)。判定(採譜を修正 / 演奏どおり / 不明)を project.json に残す
  - 人が追加・修正した音のベロシティは方法 A(モデルの出力をその位置で読む)。PEDB で B(倍音エネルギー)より正確
    (見落とした 2,767 音で相関 0.78 対 0.57、手がかりのない音でも 0.76)。発音時刻の詰め直しは手がかりのある音で誤差 19.9 -> 9.1ms
  - 論文用の方法の記述は Claude Docs「ピアノ録音からのオンセットとベロシティの推定(方法の記述・草稿)」

- 採譜 GUI の拡張(2026-11-30〜12-02、工程表 docs/annotator_plan.md の T01〜T16 はすべて完了。各タスクの判断と未確認の点は工程表の作業記録)
  - 入口: WAV 以外の録音(ffmpeg で PCM 24bit に変換。音量は変えない)、.mxl、ファイルの選択画面(--dir)、既存の MIDI を出発点にする
    (録音とのずれをモデルの発音時刻との対応で推定して補正を選ぶ。PEDB で +31ms)。同じ録音は SHA-1 で判定(source.json)
  - 修正: ペダルの編集と再調整、採譜し直す(しきい値だけなら model.npz の出力から決め直す。人の修正は retranscribe.py の規則で引き継ぐ)、
    発音時刻の確認(拡大した波形・スペクトログラム・手法ごとの候補。T で開く)
  - 発音時刻の候補(onset_check.py): 同時記録 MIDI を正解の代わりにした PEDB の試験で、partial_flux(その音高の倍音の帯域)が
    ばらつきの中央値 2.2ms・±10ms 以内 86%(ただし候補なし 34%)、broadband_flux が 5.5ms・76%(候補なし 8%)。
    人が付けた時刻での評価は scripts/transcribe/eval_onset_methods.py(確認の記録は project.json の onset_checks)
  - 名前: 2026-12-02 に editor から annotator に変えた(scripts/transcribe/annotator.py、piano_transcribe/annotator、output/annotator)
  - 保存と書き出し: **元からあるファイルを確かめずに上書きしない**(music_io/files.py。409 で確認、project.json は .bak)。
    書き出しの既定の名前は `<録音の名前>_annotated.mid` など。上書きできるのはこのアプリが書き出したファイル(meta.json に記録)だけで、
    PEDB の Disklavier の MIDI(元の名前のまま残す)は上書きできない。
    project.json の自動保存(5 秒)、MIDI・合成音源・共有用 HTML の書き出し(既定は元の録音の隣)、score_viewer への導線。
    処理条件と修正の件数は meta.json(transcription / edits / exports / start / onset_eval など)
  - 安全: annotator と viewer は Host ヘッダが localhost・IP 以外の要求を 403 にする(DNS リバインディング対策、music_io/webutil.py)
  - 作業の進め方: Opus(設計の判断・信号処理・画面の操作の仕組みに深く入るもの)と Sonnet(仕様が決まっているもの)に分け、
    タスクごとに別の作業ツリーで作って main に取り込んだ。画面の確認はヘッドレス Chrome + DevTools Protocol

## 次の作業の候補

採譜 GUI(annotator)の拡張は docs/annotator_plan.md の工程表で進める(進み具合の正本。作業の前に読み、終えたら同じコミットで更新する)。
T01〜T16 は完了。続きの作業も、工程表にタスクを足して同じ形で進める。

1. 楽譜分析: MusicXML から調・和声(ローマ数字・機能)・終止・フレーズ境界を求め、表の列に加える。自動分析は人が修正できる形にする
2. 採譜の改善のうち、対応付けを前提にするもの(docs/kong_evaluation.md): 楽譜が予測する時刻での弱い音の拾い直し、
   再検出・倍音の除去、ペダル中の離鍵(アーティキュレーション)の扱い
3. 統合 GUI の拡張: ピアノの音源での再生(合成音はペダルを反映しない)、楽譜の音符単位の強調・音符のクリックで MIDI の音を選ぶ
   (今は小節単位)、提案の精度の改善(重なる音を分離する NMF など)。
   修正の記録(project.json)を、採譜の誤りの傾向の分析や追加学習に使う
   人が付けた発音時刻を集めて候補の手法を評価・調整する(録音単位で分ける)。MIDI を出発点にしたプロジェクトで採譜し直したときの引き継ぎの確認
4. 対応付けの残りの失敗(chp-pld004-s-p2 など)、装飾の音の扱い。MusicXML の繰り返し記号の展開
5. 局所テンポの平滑化の改良(可変窓など)
6. 旋律の判定(今は上段の最高音という暫定、score_analysis/melody.py)

## 作業上の約束

- コメントと出力の文言は日本語
- 評価は曲単位・奏者単位で分けて、調整に使ったデータで精度を測らない(交差検証は1曲抜き)
- パッケージ間の依存の向きを守る(python -m pytest tests)
- 環境は uv で作る(uv sync --locked --all-extras、リポジトリ内の .venv。Python の版は .python-version、パッケージの版は uv.lock)。
  パッケージの追加は pip ではなく uv add を使い、pyproject.toml と uv.lock を一緒にコミットする。採譜モデルの重みは models/(git の管理外)
- コミットの作者はリポジトリのローカル設定(jnishii)
