# 文書の一覧

分類ごとのフォルダに置く。使い方は リポジトリ直下の README.md、前提と経緯は CLAUDE.md。

## アプリの状況(2026-12-03、T45 まで)

| アプリ | 起動 | 状態 | 主な数字(評価用データ TEST) | 次の作業 | 概要 |
|---|---|---|---|---|---|
| annotator(採譜: 録音 -> 演奏 MIDI) | `make annotator`(8090。直接起動の既定は 8765) | 使える。T01〜T28・T36・T40・T63・T64 | 音の F1 0.990、打鍵の誤差の中央値 1.9ms、ベロシティの演奏内の相関 0.95、余分な音の削除(再検出の形)の正しさ 96% | ペダル中の離鍵、追加学習、ピアノの音源での再生 | [transcription/overview.md](transcription/overview.md) |
| 楽曲分析アプリ(楽譜 -> 和声・調・終止・句) | `make analysis`(8767) | 使える。自動分析は誤りが多く、人が確かめる前提 | 調 70.3%、ローマ数字 53.3%、終止の適合率 42%・再現率 55%、句の頭 41% / 50% | 使う曲の確認、リズムの列を目的 3 で使う、外部の手法を試すか | [score_analysis/overview.md](score_analysis/overview.md) |
| 演奏の分析アプリ(楽譜の情報と演奏表現の関係) | `make performance`(8768) | 骨組み(T42)。グラフ・重ね描きは T43(内容は検討中) | 対応付けの正解率 99.2%、局所テンポの曲末の \|ずれ\| 85 -> 43ms | T43、目的 3 の分析のやり直し | [performance/overview.md](performance/overview.md) |
| 開発管理アプリ(文書を読んで並べる。研究の3つのアプリの開発の管理) | `make dev`(8769) | 使える(T45・T46)。文書は読むだけ、書くのは候補への印と質問(triage.json) | 次の作業の候補 164、食い違いの検査で要確認 0(2026-12-04) | 印と質問(docs/development/triage.json)で次の作業を決める | [development/overview.md](development/overview.md) |

評価の基準(データの分け方・正解・指標・TEST を使った記録)は [development/evaluation_policy.md](development/evaluation_policy.md)。
各アプリの概要は要約と索引で、詳しい数字と経緯はリンク先の文書が正本。タスクを終えたら工程表と概要を同じコミットで更新する。

## development/ 開発の進め方

| 文書 | 内容 |
|---|---|
| [overview.md](development/overview.md) | 開発管理アプリの概要: 機能一覧・読み取りの方法・食い違いの検査・候補への印と質問(triage.json の形と Claude が書くキー)・問題点・今後 |
| [categories.md](development/categories.md) | 分野の定義(開発管理アプリの分野のタブ): アプリごとの表(分野・タスク・文書・言葉)。今は楽曲分析(和声・終止・句・IDyOM・その他) |
| [evaluation_policy.md](development/evaluation_policy.md) | 評価の基準(全アプリ共通): データの分け方・正解・指標の定義・TEST を使った記録 |
| [plan.md](development/plan.md) | 工程表(T01〜)。タスクの仕様・完了条件・作業記録、ユーザーの決定(和声・句の方針、3つのアプリへの分離)。進み具合の正本 |
| [mac_speed.md](development/mac_speed.md) | Mac(Apple Silicon)向けの高速化の検討(T59): 採譜(Kong、MPS)・IDyOM・numpy の計算・楽譜の読み込み・テストの時間の測定と、速くする手の案と勧める順。実装(T60)の前後の時間と結果の一致(全 100 録音の採譜の比較を含む) |

## transcription/ 採譜(録音 -> 演奏 MIDI、annotator)

| 文書 | 内容 |
|---|---|
| [overview.md](transcription/overview.md) | annotator の概要: 機能一覧・工程・手法と評価・問題点・今後 |
| [annotator_spec.md](transcription/annotator_spec.md) | annotator の仕様(画面・保存・書き出し・API・楽譜との照合と提案) |
| [kong_evaluation.md](transcription/kong_evaluation.md) | 採譜モデル(Kong ら)の評価: 打鍵・離鍵・ベロシティ・ペダル、改善の検討 |
| [transkun_evaluation.md](transcription/transkun_evaluation.md) | 採譜モデル Transkun V2 と Kong の比較(T63): 音の検出・打鍵・離鍵・ベロシティ・ペダル、両モデルの一致と正しさ、既定の切り替えと提案の規則(T64) |
| [missing_recovery_evaluation.md](transcription/missing_recovery_evaluation.md) | 楽譜を手がかりにした、抜けた弱い音の拾い直しの評価(T24) |
| [extra_removal_evaluation.md](transcription/extra_removal_evaluation.md) | 余分な音を消す・つなぐ判定の評価(T25) |
| [velocity_role_evaluation.md](transcription/velocity_role_evaluation.md) | ベロシティの楽譜上の役割ごとの偏りと補正の評価(T27) |

## score_analysis/ 楽曲分析(楽譜 -> 和声・調・終止・句)

| 文書 | 内容 |
|---|---|
| [overview.md](score_analysis/overview.md) | 楽曲分析アプリの概要: 機能一覧・工程・手法と評価・問題点・今後 |
| [app_spec.md](score_analysis/app_spec.md) | 楽曲分析アプリの仕様(見る・比べる・直す) |
| [evaluation.md](score_analysis/evaluation.md) | 自作の和声・調・終止(T31)と句(T32)の方法の要約と評価(DCML の注釈との比較)、専門家の注釈を使う(T35) |
| [phrase_estimation.md](score_analysis/phrase_estimation.md) | 自作の句の境界の推定方法の説明(手がかり・重み・動的計画法・既知の誤り) |
| [methods.md](score_analysis/methods.md) | 既存手法の調査(比較表・推奨、T34)、手法を比べる仕組み、物差しの手法 LBDM と music21(T37) |
| [idyom.md](score_analysis/idyom.md) | IDyOM(予期の統計モデル)をこのリポジトリの解析に使った記録: 入出力と BCMCL の流れ(T48)、交差検証による設定の選択と曲集の見通し(T49)、IDyOM のタブと note_table の列(T50)、PEDB のバッハの 5 曲(T54)。IDyOM の入れ方・振る舞いの確かめ・かかる時間(T47・T58)は別のリポジトリ idyom-bridge の docs/(T62) |
| [chord_methods.md](score_analysis/chord_methods.md) | 和音(コード)の推定の手法のまとめ: 自作・専門家・music21・harmonic_analysis の (a)(b)(b')(c)(c') の入出力、元の論文・コードとの違い、数字(評価データの違い)、4 声を超える曲・声部に分けにくい曲への当てはめ、PEDB への予定 |
| [harmonic_analysis.md](score_analysis/harmonic_analysis.md) | Ju らの harmonic_analysis(数字付き低音から和音名)の環境・BCMCL の再現・数字付き低音なしの道((a) Algorithm E、(b') 直接の DNN、(c') 数字の推定 -> 規則)の比較(T53)、新しい版の Python・music21 で動かしたときの違い(7 節) |
| [rhythm.md](score_analysis/rhythm.md) | リズムの情報(T44): 拍子記号の拍節の強さ、シンコペーション(Longuet-Higgins & Lee、声部ごと)、内的拍節分析 IMA(Volk 2008)、音価・IOI の比、PEDB での値の分布 |

## performance/ 演奏の分析(楽譜と演奏の対比)

| 文書 | 内容 |
|---|---|
| [overview.md](performance/overview.md) | 演奏の分析アプリの概要: 機能一覧・工程・手法と評価・問題点・今後 |
| [app_spec.md](performance/app_spec.md) | 演奏の分析アプリの仕様(入力・画面の各段・予測の発音・API)、score_viewer |
| [alignment_evaluation.md](performance/alignment_evaluation.md) | 演奏 MIDI と楽譜の対応付けの評価、全自動の表と人手の表の比較 |
| [local_tempo_evaluation.md](performance/local_tempo_evaluation.md) | 局所テンポの推定法の比較(タイミングのずれとテンポの分け方の基準、T29) |
| [deviation_analysis.md](performance/deviation_analysis.md) | 目的 3 の最初の分析: 楽譜のどこでタイミングとベロシティのずれが起きるか(T33) |
| [rhythm_analysis.md](performance/rhythm_analysis.md) | 目的 3 の分析: 楽譜のリズムは演奏の強さ・間の取り方にどう表れるか(T70) |
| [idyom_performance.md](performance/idyom_performance.md) | IDyOM を演奏に当てはめる(T52、バッハの 13 演奏): 事前の仮説、楽譜の IC と演奏のずれの回帰、演奏の発音間隔・音高の予期と楽譜の音価との比較、強さ・タイミングのずれの予測しやすさ |
