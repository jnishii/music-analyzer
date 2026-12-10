# 分野の定義(開発管理アプリ)

開発管理アプリ(`make dev`)が、タスク・次の作業の候補・手法と評価を分野に分けてタブで見せるための定義(T57)。今は楽曲分析だけ。
アプリは `src/dev_dashboard/sources.py` でこの表を読み、`dashboard.py` で当てはめる。複数の分野に入ってよく、どれにも当たらないものは「その他」になる。

- タスク: 工程表の ID(`T47〜T52` のような範囲も使える)。タスクは ID だけで分野を決める
- 文書: docs/ からの相対パス。候補は出どころの文書、手法と評価は節の中のリンク先で当てる
- 言葉: 候補の本文・出どころ、手法と評価の見出しに含まれていれば当てる(・で区切る)
- 工程表にないタスク・ない文書は、食い違いの検査(開発管理アプリの 5)に印(info)で出る

## 楽曲分析

| 分野 | タスク | 文書 | 言葉 |
|---|---|---|---|
| 和声 | T31・T34・T35・T37・T53・T55 | score_analysis/evaluation.md・score_analysis/methods.md・score_analysis/harmonic_analysis.md・score_analysis/chord_methods.md | 和音・和声・コード・局所の調・調性・主調・転調・調判定・ローマ数字・和声機能・数字付き低音・harmonic_analysis |
| 終止 | T31・T32・T35 | score_analysis/evaluation.md | 終止・半終止・PAC・HC |
| 句 | T32・T37 | score_analysis/phrase_estimation.md・score_analysis/evaluation.md・score_analysis/methods.md | 句の・句境界・フレーズ・LBDM・旋律の判定・上の輪郭 |
| IDyOM | T47〜T52・T54・T58 | score_analysis/idyom.md | IDyOM・サプライズ・エントロピー・予期 |
| その他 | T30・T38・T39・T41・T44・T56 | | |
