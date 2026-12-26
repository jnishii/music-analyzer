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
    (annotator の和声・句の帯は楽譜ごとの TSV を music_io/analysis_tsv.py で読むだけ。T40 で例外をなくした)
  - 「楽譜を手がかりにした採譜」(統合 GUI)は採譜の側(piano_transcribe/annotator)。楽譜分析とは別の工程
  - performance_analysis は採譜のコードに依存せず、MIDI ファイルで受け取る
  - dev_dashboard(開発管理アプリ、make dev、T45)は music_io だけに依存し、docs/ と CLAUDE.md を読んで並べるだけ。文書の形に頼る読み取りは sources.py に集める
  - scripts/ も同じ単位(transcribe/, performance/, score/, dev/)に分ける
  - IDyOM の入出力(出来事の形・:lisp・出力・SBCL の呼び出し・観点の選択)と Lisp のスクリプト、IDyOM 自体の文書(入れ方・振る舞いの確かめ・かかる時間)は
    別のリポジトリ idyom-bridge(https://github.com/jnishii/idyom-bridge、private。手元は隣の `../idyom-bridge`、T62。Python 側は MIT、lisp/ は GPL-3.0-or-later)。
    pyproject.toml で git のタグ(今は v0.2.0)を指して読み込み、music_io/idyom.py・idyom_select.py はその名前をそのまま見せて、
    このリポジトリに固有の部分(結果の置き場所・note_table の列)だけを持つ。IDyOM の文書のうちこのリポジトリに残すのは BCMCL・PEDB・アプリに固有のこと(docs/score_analysis/idyom.md の 6 節以降)
  - idyom-bridge を変えるとき: 手元の ../idyom-bridge で直して `uv run pytest` -> このリポジトリで `uv pip install -e ../idyom-bridge` にして
    `python -m pytest tests` -> idyom-bridge にタグ(v0.2.0 の次の v0.2.1 など)を付けて push -> このリポジトリで
    `uv add "idyom-bridge @ git+https://github.com/jnishii/idyom-bridge" --tag <タグ>`(pyproject.toml と uv.lock を一緒にコミット。uv sync で editable は戻る)
- 中心のデータ構造は「楽譜の音符1つを1行とする表」(performance_analysis/note_table.py)。楽譜分析の結果も、演奏のずれも、この表の列として足していく
- 処理の流れ: 録音 -> [採譜] -> 演奏MIDI -> [楽譜との対応付け] -> 音符ごとの表 -> [楽譜分析の列を追加] -> 統計分析
- 録音からの推定は「楽譜情報つき」: 楽譜から予測した時刻の近くだけを探す。採譜モデルの下書きを楽譜で補正する形を目指す
- ベロシティは録音環境で絶対値が変わるので、分析では演奏内で標準化した値(velocity_z)を基本にする
- 和声は、専門家の注釈があればそれを使い、なければ自動推定する(良い既存手法があればそれを使う)。どちらもユーザーが修正でき、
  人の修正を優先する。annotator だけでなく今後の解析にも使う。句(フレーズ)の推定も方法を文書化し、結果を表示できるようにする(2026-12-03 の決定)
- 役割の分担(2026-12-03 の決定): 音の追加・修正・発音時刻の補正は annotator(採譜)の役割。演奏の分析は annotator の出力を直さず、
  楽譜上の和声・リズム・句などの情報が演奏表現にどう反映されているかを分析する

## データ

- CrestMusePEDB 2nd edition(リポジトリ直下の `data/`、100演奏・42曲、奏者 p1/p2)。`data` は実際の置き場所へのシンボリックリンク
  (git の管理外)。演奏名のフォルダが直下に並ぶ(例: `data/bac-inv001-o-p1/` に .wav・.mid・.xml・fmt3x・auto_match)。
  スクリプトの既定もここ(music_io/pedb.py。`--data` か環境変数 `PEDB_DIR` で変えられる)
- 登録制の研究用データ。**リポジトリに入れない・公開しない**。出力(output/)も git の管理外
- 演奏名の o/s は「奏者自身の解釈 / 指定された解釈」と思われる。h, a, w, p, f, m などの記号は未確認
- 録音は Disklavier で MIDI と同時記録。WAV は MIDI より約30〜60ms早い一定のずれ(時計のずれは見られない)
- xml は演奏から作ったものではなく楽譜。`*auto_match*.txt` が人手で修正された対応付けの正解
- 専門家の和声の注釈: リポジトリ直下の `expert/`(git の管理外。環境変数 `HARMONY_EXPERT_DIR` で変えられる)に
  DCML の注釈(`expert/dcml/<mozart_piano_sonatas など>/harmonies/*.tsv` と LICENSE)。**CC BY-NC-SA 4.0 なのでリポジトリに入れない・公開しない**。
  PEDB の 6 曲に対応(score_analysis/expert.py)。和声・終止・句は「人が直した TSV > 専門家の注釈 > 自動分析」の順に使う
- IDyOM の学習データ: バッハのコラール集 BCMCL(リポジトリ直下のリンク `BCMCL/`、git の管理外、CC BY 4.0。リンクがなければ music_io/bcmcl.py が確かめた版を初回だけ ~/.cache/bcmcl に落とす)。IDyOM 本体(GPL-3、Common Lisp)もリポジトリの外に置く
  (idyom-env。入れ方は `python -m idyom_bridge.install`、既定の場所は ~/.local/share/idyom-env。この Mac ではそこが /Users/jun/git/8-Claude/music-analysis/idyom-env へのリンク)

## これまでの結果(2026-11-19〜12-10)

- 音符ごとの表: 100演奏で作成済み。インヴェンション1番では4演奏とも7小節目(ト長調への終止)と15小節目(イ短調への終止)でテンポが落ちる
- 録音からの推定(scripts/transcribe/eval_transcription.py、全100演奏、詳細は README)
  - 高解像度ピアノ採譜モデル(Kong ら、kong.py)が圧倒的に良い: 音符F1 0.96、発音誤差の中央値 約2ms、
    ベロシティ相関 0.88(絶対値は線形補正が必要、補正後の平均絶対誤差 約6)、ペダルF1 0.88。今は録音の手がかり(フレームごとの出力)に使う(音符の基本は下の Transkun)
  - Kong の離鍵は「音が止んだ時刻」(ペダルで伸びた音の終わり)。MIDI の離鍵(鍵を離した時刻)とは別物
  - 詳しい評価は docs/transcription/kong_evaluation.md。打鍵は中央値 1.8ms、和音内の時間差も相関 0.79。抜けた音は弱い音に集中、
    余分な音の6割は再検出と倍音。ペダルを離していれば離鍵も約10ms。ベロシティは演奏内の相関 0.89、音高を入れた補正で平均絶対誤差 5.2
  - Transkun V2(transkun.py、T63、docs/transcription/transkun_evaluation.md)は Kong を上回る: 音符F1 0.990、演奏内のベロシティ相関 0.951。
    離鍵は「鍵を離した時刻」。T64 で録音の MIDI 化の既定にした(音符・ペダルは Transkun、再調整・候補・提案の根拠は Kong の出力。換算は combine.py)。
    楽譜にない音も両方のモデルが検出していれば 89% は本物なので、消す提案は再検出の形と Kong が検出していない音だけ。
    楽譜を使わない見落としの候補(点線)は正しいのが 6.4% だけ(T69)。まとめて受け入れない
  - 楽譜情報つきの自作方式(guided.py)は、調整に使った8演奏以外では中央値 約15ms、11演奏で DTW が全体として外れる
  - 組み合わせ(hybrid、guided.assign_draft): Kong の音を guided の予測時刻の近くで楽譜に割り当てる。
    guided の外れをそのまま引き継ぐので、抜けた音の検出には使えない
- 演奏MIDIと楽譜の対応付け(alignment/align.py、詳細は docs/performance/alignment_evaluation.md)
  - 楽譜音の対応の正解率: 同時記録MIDI 99.2%、Kong の出力 98.6%(TEST。ただし TEST を見て DTW を1度直した後。最初は 97.1% / 96.6%)
  - 全自動(録音 -> Kong -> 対応付け -> 表)の表は、人手の match からの表と 局所テンポ 相関 0.999、タイミングのずれ 0.945(中央値 2ms)、
    velocity_z 0.888。音の長さの比だけは使えない(Kong の離鍵)
  - 調整は DEV_PIECES(scripts/performance/eval_alignment.py)の7曲だけ。TEST を見て直すのは避ける
  - match ファイルの装飾の音の主(対応状態 0)の決め方は一定しない。装飾の音のラベルの正解率は 8 割程度
- 局所テンポ(2026-12-03 改良、performance_analysis/tempo.py、docs/performance/local_tempo_evaluation.md): 前後4拍の局所線形回帰を基本に、
  最後の出来事とフェルマータの次で区切り、偏りの大きい所だけ窓を狭める(adaptive、既定)。TEST で曲末の |ずれ| 85 -> 43ms、
  フェルマータの前の偏り −279 -> +5ms、本体は 95.5% の音で 10ms 未満の変化。以前の方法は --tempo fixed。
  最後の音の timing_dev は「手前のテンポを延ばした時刻からの遅れ」。楽譜にない長い間では区切らない

- 楽譜分析の列(2026-12-03): 楽譜上の役割(music_io/roles.py。和音の中の位置 chord_role・同時の数 chord_size・staff_role)と、
  調・和声・終止(score_analysis/harmony.py、docs/score_analysis/evaluation.md。key/roman/function/cadence/beats_to_cadence/next_cadence)。
  和声の自動分析は DCML の注釈との比較で TEST の調 70%・ローマ数字 53%・終止の適合率 42%・再現率 55% と誤りが多い。
  結果は output/score_analysis/<楽譜名>.harmony.tsv に書き、人が直したファイル(auto-sha1 が合わない)を優先し、上書きしない。
  分析に使う曲は人が確かめる前提。DCML の注釈は CC BY-NC-SA で、リポジトリに入れない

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

- 採譜 GUI の拡張(2026-11-30〜12-02、工程表 docs/development/plan.md の T01〜T16 はすべて完了。各タスクの判断と未確認の点は工程表の作業記録)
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

- 採譜 GUI の続き(2026-12-02〜03、T17〜T28)
  - 1段の楽譜(波形・ピアノロールのすぐ上、音符単位の対応の線)、再生中の音符の強調、小節線、縦の拡大、波形の dB 表示、割れた音をつなぐ
  - 採譜の高速化: MPS・CUDA では区間をまとめてモデルに通す(kong.py、Mac で 48.5 -> 20.1 秒、結果は同じ)。
    T60(2026-12-10)で MPS の既定を torch.stft・16 区間にした(全 100 録音のモデルの時間 44.4 -> 14.5 分、評価の値は小数3桁まで同じ。
    KONG_STFT=conv KONG_BATCH=8 で前の動作。docs/development/mac_speed.md)
  - 提案の精度の評価(docs/transcription/missing_recovery_evaluation.md、extra_removal_evaluation.md):
    - 余分な音を消すのが正しいかは、その位置の発音の出力の山(peak)でほぼ決まる(AUC 0.93)。peak < 0.7 は 98% 正しい、≥ 0.9 は 93% が本物。
      後ろの音とつなぐのは消すより悪い。提案の信頼度はこの段の正しさにした
    - 抜けの候補の半分は奏者が弾いていない楽譜の音(主に和音の内声)で、録音の手がかりを組み合わせても改善は小さい(AUC 0.74 -> 0.77)。
      手がかりのない抜けは「演奏どおり」を勧める。まとめて当てはめるのは信頼度 0.9 以上だけ
  - ベロシティの役割ごとの偏り(docs/transcription/velocity_role_evaluation.md): 偏りは小さく、役割での補正は旋律と伴奏の差を出しすぎるので入れない。
    補正なしの velocity_z で旋律−伴奏の差は平均 0.98 倍、和音ごとの差は傾き 0.8(効果の大きさが約 0.8 倍に小さく出る)

- 3つのアプリへの分離(2026-12-03、T38〜T42。工程表の「3つのアプリへの分離」)
  - annotator(採譜、make annotator): 録音 -> 演奏 MIDI。音の追加・修正・発音時刻・ペダルを直す。和声・句の帯は楽譜ごとの TSV を読むだけ
  - 楽曲分析アプリ(score_analysis/app、make analysis、ポート 8767): 楽譜だけで和声・調・終止・句を推定・比較・修正する正本。
    推定の並びは 人の修正 > 専門家 > 自動 > methods/<手法>。直すと楽譜ごとの TSV に人が直したファイルとして書く(409・.bak・取り消し)
  - 演奏の分析アプリ(performance_analysis/app、make performance): 楽譜の情報が演奏表現にどう反映されているかを見る。何も直さない。
    annotator に近い横のタイムラインに、1段の楽譜(予測の時刻)・和声と句の帯・ロール(予測と実際の発音のずれ)・グラフ(T43 で局所テンポ・ずれと強さ・伸び縮み・IDyOM の IC の段、同じ曲の演奏の重ね描きと分析のタブを足した)
  - アプリどうしはファイルだけでつなぐ: 演奏 MIDI と、楽譜ごとの分析の TSV(output/score_analysis/<楽譜名>.harmony.tsv。和声・調・終止・句。
    読み書きは music_io/analysis_tsv.py)。score_viewer(楽譜と書き起こしの比較)は今のまま残す
  - Verovio の描画スレッドは alignment/notation.py の RENDER_THREAD を全アプリで共有する(別のスレッドだと同じプロセスで後から描く方が失敗する)
  - 既存手法の調査(docs/score_analysis/methods.md): 和声・調・句の比較表、LBDM・music21 を試した(自作より低い)。外部の手法(AnalysisGNN など)は未試用

## 次の作業の候補

採譜 GUI(annotator)の拡張は docs/development/plan.md の工程表で進める(進み具合の正本。作業の前に読み、終えたら同じコミットで更新する)。
T01〜T70 は完了(楽譜分析・演奏の分析のアプリも同じ工程表で管理している)。続きの作業も、工程表にタスクを足して同じ形で進める。

1. 楽曲分析アプリの続き: 手法のタブとリズムのタブ(T44)は完了(docs/score_analysis/rhythm.md)。リズムの列を使った目的 3 の分析は T70 で済
   (docs/performance/rhythm_analysis.md。強い拍ほど直前の間隔が長い。拍の上の音は強くない。3:1 の比は縮む)。
   演奏の分析アプリの続き(全曲の集計の画面など。T43 は完了)
   IDyOM(T47〜T54・T58 は完了、docs/score_analysis/idyom.md): 人が確かめた和声・句の TSV で T52・T54 をやり直す。
   バッハの鍵盤曲での長期モデル(LTM)の学習を検討する
2. 楽譜分析の続き: 分析に使う曲の TSV を楽曲分析アプリで人が確かめる。外部の手法(AnalysisGNN、AugmentedNet)を試すか。
   次の比較の評価データ(PEDB にない DCML の曲)。目的 3 の分析(docs/performance/deviation_analysis.md)は専門家の注釈の 6 曲と Transkun の表でやり直した(T67。H1・H4・H5 の結論は同じ)。人が確かめた TSV ができたらもう一度
3. 採譜の改善の残り: ペダル中の離鍵(楽譜の音価とテンポからの事前の予測)、追加学習(修正の記録がたまってから)
4. 統合 GUI の拡張: ピアノの音源での再生(合成音はペダルを反映しない)、ペダルの修正の件数を meta.json に入れる、
   判定の履歴(楽譜を差し替えたとき)を画面で見る、提案の精度の改善(重なる音を分離する NMF など)。
   修正の記録(project.json)を、採譜の誤りの傾向の分析や追加学習に使う
   人が付けた発音時刻を集めて候補の手法を評価・調整する(録音単位で分ける)。
5. 対応付けの残りの失敗(chp-pld004-s-p2 など)、装飾の音の扱い。MusicXML の繰り返し記号の展開
6. 局所テンポの残り: 楽譜にない長い間での区切り、休符のフェルマータ、Kong から作った表での評価
7. 旋律の判定(今は上段の最高音という暫定、score_analysis/melody.py)

## 作業上の約束

- コメントと出力の文言は日本語
- 作業の始めに docs/development/triage.json を読み、答えのない質問に答え、採用された候補を工程表のタスクにする
  (開発管理アプリで付けた印と質問。書き方は docs/development/overview.md の 4.4)
- 文書は docs/ の分類のフォルダに置き、docs/README.md の一覧に足す。タスクを終えたら、工程表(docs/development/plan.md)と、
  そのアプリの概要(docs/<分類>/overview.md の機能一覧・問題点・今後)を同じコミットで更新する。評価用データ(TEST)を見たら
  docs/development/evaluation_policy.md の記録に足す
- 評価は曲単位・奏者単位で分けて、調整に使ったデータで精度を測らない(交差検証は1曲抜き)
- パッケージ間の依存の向きを守る(python -m pytest tests)
- 環境は uv で作る(uv sync --locked --all-extras、リポジトリ内の .venv。Python の版は .python-version、パッケージの版は uv.lock)。
  パッケージの追加は pip ではなく uv add を使い、pyproject.toml と uv.lock を一緒にコミットする。採譜モデルの重みは models/(git の管理外)
- コミットの作者はリポジトリのローカル設定(jnishii)
