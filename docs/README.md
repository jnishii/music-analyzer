# 文書の一覧

分類ごとのフォルダに置く。使い方は リポジトリ直下の README.md、前提と経緯は CLAUDE.md。

## development/ 開発の進め方

| 文書 | 内容 |
|---|---|
| [plan.md](development/plan.md) | 工程表(T01〜)。タスクの仕様・完了条件・作業記録、ユーザーの決定(和声・句の方針、3つのアプリへの分離)。進み具合の正本 |

## transcription/ 採譜(録音 -> 演奏 MIDI、annotator)

| 文書 | 内容 |
|---|---|
| [annotator_spec.md](transcription/annotator_spec.md) | annotator の仕様(画面・保存・書き出し・API・楽譜との照合と提案) |
| [kong_evaluation.md](transcription/kong_evaluation.md) | 採譜モデル(Kong ら)の評価: 打鍵・離鍵・ベロシティ・ペダル、改善の検討 |
| [missing_recovery_evaluation.md](transcription/missing_recovery_evaluation.md) | 楽譜を手がかりにした、抜けた弱い音の拾い直しの評価(T24) |
| [extra_removal_evaluation.md](transcription/extra_removal_evaluation.md) | 余分な音を消す・つなぐ判定の評価(T25) |
| [velocity_role_evaluation.md](transcription/velocity_role_evaluation.md) | ベロシティの楽譜上の役割ごとの偏りと補正の評価(T27) |

## score_analysis/ 楽曲分析(楽譜 -> 和声・調・終止・句)

| 文書 | 内容 |
|---|---|
| [app_spec.md](score_analysis/app_spec.md) | 楽曲分析アプリの仕様(見る・比べる・直す) |
| [evaluation.md](score_analysis/evaluation.md) | 自作の和声・調・終止(T31)と句(T32)の方法の要約と評価(DCML の注釈との比較)、専門家の注釈を使う(T35) |
| [phrase_estimation.md](score_analysis/phrase_estimation.md) | 自作の句の境界の推定方法の説明(手がかり・重み・動的計画法・既知の誤り) |
| [methods.md](score_analysis/methods.md) | 既存手法の調査(比較表・推奨、T34)、手法を比べる仕組み、物差しの手法 LBDM と music21(T37) |

## performance/ 演奏の分析(楽譜と演奏の対比)

| 文書 | 内容 |
|---|---|
| [alignment_evaluation.md](performance/alignment_evaluation.md) | 演奏 MIDI と楽譜の対応付けの評価、全自動の表と人手の表の比較 |
| [local_tempo_evaluation.md](performance/local_tempo_evaluation.md) | 局所テンポの推定法の比較(タイミングのずれとテンポの分け方の基準、T29) |
| [deviation_analysis.md](performance/deviation_analysis.md) | 目的 3 の最初の分析: 楽譜のどこでタイミングとベロシティのずれが起きるか(T33) |

演奏の分析アプリの仕様はまだ独立した文書がない(工程表の T42 と README の「演奏の分析(GUI)」)。
