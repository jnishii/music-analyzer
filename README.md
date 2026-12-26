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
    roles.py             楽譜上の役割(同じ時刻に始まる音の中での位置と数。和音の最高音・内声・最低音・単音)
  alignment/             楽譜と演奏の対応付け(共通の土台)      依存: music_io
    align.py             演奏の音と楽譜の音の対応付け(matchファイルと同じ形で出力)
    notation.py          違い(抜け・余分・弾き間違い・リズム)と、演奏を楽譜に書き起こす。Verovio での描画(ページ・1段の楽譜)
  piano_transcribe/      録音 -> 演奏MIDI                      依存: music_io, alignment
    transkun.py          採譜モデル Transkun V2(採譜の基本)。torch が必要
    kong.py              高解像度ピアノ採譜モデル(Kong ら)。フレームごとの出力を録音の手がかりに使う。torch が必要
    combine.py           2つのモデルの時刻とベロシティの換算、一致の判定
    refine.py            人が直した音を、録音(モデルのフレームごとの出力)に合わせて詰め直す
    onset_eval.py        発音時刻の確認の記録(onset_checks)の整え方と、候補の手法の評価の集計
    velocity.py          倍音エネルギーによるベロシティ推定(方法 B。比較用)
    annotator/              採譜の確認・修正の統合 GUI(録音・MIDI・楽譜の照合と修正。ブラウザで開く)
    guided.py            楽譜情報つきの推定(学習済みモデルなし)、下書きの音の楽譜への割り当て
    evaluate.py          推定と正解の比較(音符単位のF1、発音誤差、ベロシティ、ペダル)
  score_analysis/        楽譜の分析                            依存: music_io
    melody.py            旋律の判定(暫定: 上段の最高音)
    harmony.py           局所の調・和声(ローマ数字・機能)・終止の自動分析と、人が直せる TSV の読み書き
    phrase.py            句(フレーズ)の境界(休み・打鍵の間隔・終止の候補・拍節・句の長さの規則)
    expert.py            専門家の和声の注釈(DCML)を楽譜の位置に対応させて分析にする(繰り返しの展開・括弧も)
    app/                 楽曲分析アプリ(ページの楽譜に分析を重ねて見る・推定を比べる・直す・楽譜の音を鳴らす。ブラウザで開く)
  performance_analysis/  楽譜と演奏MIDIの対比                  依存: music_io, score_analysis, alignment
    viewer/              元の楽譜と演奏から書き起こした楽譜を並べて表示する GUI
    app/                 演奏の分析アプリ(横のタイムラインに 1段の楽譜・和声と句・予測と実際の発音のずれ・局所テンポ)
    note_table.py        音符1つを1行とする表(局所テンポ、タイミングのずれ、ベロシティ など)
    tempo.py             局所テンポの推定(曲末・フェルマータで区切り、テンポが急に変わる所だけ窓を狭める)
  dev_dashboard/         開発管理アプリ(docs/ と CLAUDE.md を読んで並べる。書くのは候補への印と質問だけ)  依存: music_io
    sources.py           文書の読み取り(文書の形に頼る所はここだけ)
    dashboard.py         画面の中身(全体・次の作業の候補・タスク・手法と評価・食い違いの検査・文書)
scripts/
  transcribe/            annotator.py, eval_transcription.py, report_kong.py, transcribe_to_midi.py, save_kong_frames.py,
                         eval_added_velocity.py, eval_refine_onset.py, eval_score_autofix.py, eval_onset_methods.py,
                         eval_velocity_role.py, eval_candidates.py
  performance/           performance_app.py, score_viewer.py, make_note_tables.py, align_midi.py, eval_alignment.py, compare_note_tables.py,
                         check_musicxml.py, plot_tempo.py, eval_local_tempo.py, analyze_deviation.py, analyze_rhythm.py,
                         analyze_dotted.py
  score/                 analysis_app.py, analyze_harmony.py, eval_harmony.py, list_expert.py, method_tsv.py, compare_methods.py,
                         baseline_methods.py(物差しの手法: LBDM と music21)、harmonic_analysis/(T53。外の環境で動かすものを含む)
  dev/                   dev_app.py(開発管理アプリ)
docs/                    文書。分類と一覧は docs/README.md
  development/           工程表(plan.md)、評価の基準、開発管理アプリの概要、候補への印と質問(triage.json)
  transcription/         採譜(annotator)の仕様と、採譜モデル・提案の評価
  score_analysis/        楽曲分析(和声・調・終止・句)の方法・評価・既存手法の調査、楽曲分析アプリの仕様
  performance/           対応付け・局所テンポの評価、目的 3 の分析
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

### 専門家の和声の注釈(任意)

和声・終止・句は、専門家の注釈がある曲ではそれを使う(使う順: 人が直した TSV > 専門家の注釈 > 自動分析)。
今使えるのは DCML(Digital and Cognitive Musicology Lab)の注釈で、PEDB の 6 曲(ベートーヴェンの悲愴の 3 楽章、
モーツァルト K.331 第1楽章、ショパンのマズルカ Op.17-4・Op.30-2)に対応させてある(`score_analysis/expert.py` の CATALOG)。

- 置き場所: 引数 `--expert` > 環境変数 `HARMONY_EXPERT_DIR` > 既定値 リポジトリ直下の `expert/`(git の管理外。シンボリックリンクでもよい)。
  `expert/dcml/<リポジトリ名>/harmonies/<曲>.harmonies.tsv` の形に置く(https://github.com/DCMLab の
  mozart_piano_sonatas・beethoven_piano_sonatas・chopin_mazurkas の harmonies と LICENSE)
- ライセンス: DCML の注釈は **CC BY-NC-SA 4.0**(表示・非営利・継承)。リポジトリにもコミットにも入れない。
  注釈から作った TSV(output/score_analysis/)の頭には、元の注釈のファイルとライセンスが書かれる。
  これを使った結果を公開するときは、DCML の注釈であることを表示し、非営利・同じライセンスの条件に従う
- 注釈がない・置いていないときは、これまでどおり自動分析を使う

## 使い方

```sh
# 録音 -> MIDI
python3 scripts/transcribe/transcribe_to_midi.py --wav 録音.wav --out 推定.mid   # 既定は Transkun(--method kong も可)
python3 scripts/transcribe/transcribe_to_midi.py --method hybrid --perf bac-inv001-o-p1 --out output/bac-inv001-o-p1.est.mid
python3 scripts/transcribe/eval_transcription.py            # 3方式の比較 -> output/transcription/
python3 scripts/transcribe/report_kong.py                   # Kong の詳しい評価 -> output/transcription/kong_report/
python3 scripts/transcribe/run_transkun.py                  # Transkun V2 での採譜 -> output/transcription/transkun/
python3 scripts/transcribe/compare_models.py                # Kong と Transkun V2 の比較 -> output/transcription/model_comparison/

# 楽譜と演奏の対比
python3 scripts/performance/make_note_tables.py             # 人手の match から -> output/note_tables/
python3 scripts/performance/make_note_tables.py --source transkun   # 録音 -> Transkun -> 自動の対応付け -> output/note_tables_transkun/
python3 scripts/performance/make_note_tables.py --tempo fixed --out output/note_tables_fixed   # 以前の局所テンポ(前後4拍の固定の窓)
#   演奏ごとの処理は CPU の数だけ並べる(--jobs N で変える。出力は並べ方によらずバイト単位で同じ。100 演奏で 15 秒 -> 2.4 秒)
python3 scripts/performance/align_midi.py --midi 演奏.mid --fmt3x 楽譜_fmt3x.txt --out 出力   # 任意の MIDI を対応付け
python3 scripts/performance/eval_alignment.py --source midi --split test    # 対応付けの評価
python3 scripts/performance/compare_note_tables.py output/note_tables_transkun  # 自動の表と人手の表の比較
python3 scripts/performance/plot_tempo.py bac-inv001-o-p1 bac-inv001-s-p1 bac-inv001-o-p2 bac-inv001-s-p2
# 表の楽譜上の役割の列(装飾音は空): chord_role = 同じ時刻に始まる音の中の位置(single 単音 / top 最高音 / inner 内声 / bottom 最低音)、
#   chord_size = 同じ時刻に始まる音の数、staff_role = 同じ譜表の中だけで見た位置(記号は chord_role と同じ)
python3 scripts/performance/eval_local_tempo.py --split test   # 局所テンポの推定法の比較(docs/performance/local_tempo_evaluation.md)
python3 scripts/performance/analyze_deviation.py [--dcml <DCML の注釈>]   # 楽譜の位置ごとのずれの分析 -> output/deviation_analysis/(docs/performance/deviation_analysis.md)
python3 scripts/performance/idyom_performance.py regress    # IDyOM を演奏に当てはめる(T52、バッハの 13 演奏。docs/performance/idyom_performance.md): 楽譜の IC と演奏のずれの回帰
python3 scripts/performance/idyom_performance.py prepare    # 演奏の流れ(発音間隔の比・音高・強さ・タイミングの段階)を IDyOM に取り込む(作業のフォルダ --work)
python3 scripts/performance/idyom_performance.py run        # 1 曲抜きの STM・LTM・BOTH+(約 30 分)-> write(output/performance_analysis/idyom/<演奏名>.<線>_<流れ>_<モデル>.tsv)-> summary
# 表の楽譜分析の列: key 局所の調(大文字=長調、小文字=短調)、roman ローマ数字、function T/S/D、
#   cadence その位置に到着する終止(PAC/IAC/HC/DC)、beats_to_cadence 次の終止までの四分音符の数、next_cadence 次の終止の種類、
#   phrase 句の番号、phrase_pos 句の中の位置(0〜1)、beats_from_phrase_start / beats_to_phrase_end 句の頭から / 次の句の頭までの四分音符の数
# 表の IDyOM の列(T50。結果 output/score_analysis/idyom/<組>/<楽譜名>.<流れ>.tsv があるときだけ。なければ空): idyom_melody_ic・idyom_melody_entropy(旋律のその音符の
#   IC・エントロピー、bit)、idyom_bass_*(バス)、idyom_harmony_*(その音を含む切り口・和音の値。流れは chord_d_rel。docs/score_analysis/idyom.md の 9 節)
# 表のリズムの列(T44。楽譜から。docs/score_analysis/rhythm.md): metric_weight 拍子記号の拍節の格子の重み(4/4 は 1 拍目 7・3 拍目 6・2 と 4 拍目 5・八分の裏 4)、
#   metric_level その位置の最も上の段(bar・group・beat・div1〜div4・off)、syncopation シンコペーションの強さ(Longuet-Higgins & Lee 型、声部ごと。なければ 0)、
#   ima_weight・ima_spectral 内的拍節分析の metric / spectral weight(Volk 2008 の W_{2,2}・SW_{2,2}。全パートの発音から)、ima_norm 曲の最大で割った W(0〜1)、
#   ima_rank_diff IMA の順位 − 拍節の順位(正なら拍子記号より強い)、ioi_beats 同じ声部の次の発音までの四分音符の数、ioi_ratio その IOI ÷ 前の IOI、
#   dur_ratio_prev 音の長さ ÷ 前の音の長さ、dots 付点の数、tuplet 連符('3:2' など)

# 楽譜分析(調・和声・終止・句)
python3 scripts/score/analyze_harmony.py                    # PEDB の全楽譜 -> output/score_analysis/<楽譜名>.harmony.tsv
python3 scripts/score/analyze_harmony.py 楽譜.xml           # 任意の MusicXML
#   専門家の注釈のある楽譜は注釈から作る(TSV の頭に「# expert: 注釈のファイル」。--auto-only で自動分析だけ)
#   TSV は人が直せる(値の書き換え・行の追加と削除)。句の頭は和音と別の表(形式 2。T56。古い形の phrase の列も読む)。
#   あれば note_table は自動分析より優先して使う。
#   人が直したファイル(auto-sha1 の印が合わない)は書き直さない(--overwrite で書き直し、元を .bak に残す)。
#   注釈から作ったファイルは、自動分析では上書きしない
python3 scripts/score/list_expert.py                        # 注釈のある PEDB の楽譜の一覧と、小節の対応の確かめ(和音の音の割合)
python3 scripts/score/eval_harmony.py                       # DCML の注釈との比較(和声・終止・句の頭。docs/score_analysis/evaluation.md)
#   --source expert で注釈から作った分析を同じ注釈と比べる(変換の確かめ)、--source load で load_or_analyze の結果を比べる
# 推定の手法の比較(既存の手法の調査と比べ方は docs/score_analysis/methods.md)
python3 scripts/score/method_tsv.py auto                    # 手法ごとの結果 -> output/score_analysis/methods/<手法>/<楽譜名>.harmony.tsv
python3 scripts/score/method_tsv.py lbdm                    # 物差しの手法(依存なし): 句は lbdm、調・和声は music21 と music21-simple
python3 scripts/score/method_tsv.py <手法> --result <結果> 楽譜.xml  # 外部の手法の結果(ラベルの表)を同じ形に
python3 scripts/score/method_tsv.py ha_direct 楽譜.xml      # harmonic_analysis の (b') の和音名(重みは models/ha_direct_bcmcl.npz、既定は小節ごと。-half・-beat・-slice)
python3 scripts/score/method_tsv.py ha_direct 楽譜.xml --units  # 楽曲分析アプリで指定した楽譜ごとの単位(<楽譜名>.units.tsv)で判定(T55。1 音の切り口は除く、-keep1 で T53 のまま)
python3 scripts/score/method_tsv.py ha_rule_e --result <Algorithm_E の出力> 楽譜.xml  # (a) Algorithm E(外の環境で動かす。docs/score_analysis/harmonic_analysis.md)
python3 scripts/score/compare_methods.py                   # methods/ の手法を DCML の注釈で並べて評価(手法ごと・曲ごと)
#   手法が推定しないもの(句だけの手法の調・和声など)は「-」(TSV の頭の「# 推定しないもの:」の行)

python3 -m pytest tests
```

## 採譜の確認・修正(GUI)

録音から採譜モデルで作った MIDI(または手元の MIDI)を、楽譜と録音に照らして人が確かめ、直して保存するブラウザの画面。
細かい決まり・ファイルの形・API は [docs/transcription/annotator_spec.md](docs/transcription/annotator_spec.md)。

```sh
make annotator                                   # または python3 scripts/transcribe/annotator.py(ブラウザで http://127.0.0.1:8765/ が開く)
python3 scripts/transcribe/annotator.py --dir ./data   # 「選ぶ…」の一覧をこのフォルダから始める。ほかのオプションは仕様を参照
```

### 使い方

1. **開く**: 起動すると「開く」画面が出る(あとから「開く…」か ⌘O)。
   - 「フォルダを選ぶ…」で録音のあるフォルダを選ぶ。中の録音と楽譜(MusicXML)が自動で選ばれる。
     違っていれば、それぞれの「変更…」で選び直す(楽譜を使わないなら「なし」)
   - 「作る(採譜を始める)」。採譜には録音の長さの約 1/3 かかる(初回はさらにモデルの読み込みに約1分)。
     その録音から作ったプロジェクトがあれば、ボタンは「開く」になり、続きから作業できる
   - 手元の MIDI(Disklavier の記録や別の採譜ソフトの結果)を直したいときは、「出発点の MIDI」の「選ぶ…」で指定する
     (フォルダに MIDI があっても自動では選ばない)。録音とのずれの推定が出るので、補正するかを選ぶ
   - 最近のプロジェクトは、下の一覧をクリックしても開ける
2. **聴いて確かめる**: スペースで再生。「録音 / MIDI / 両方」と音量のつまみで聴き比べる。目盛りか波形をクリックした位置から再生する。
   ⏮ か Home で頭に戻る。表示の時間の幅は「時間」の －/＋ か Ctrl/⌘+ホイール。ピアノロールの縦は「音域」の －/＋ と「合わせる」
   (弾いた音の音域に合わせる)。波形の縦は「波形」で ×½〜×32 / dB(切れた所は上下の端が赤)。Alt/⌥+ホイールでも、
   波形の上なら波形の倍率、ピアノロールの上なら音域が変わる
3. **楽譜との違いを見る**(楽譜を指定したとき): 左に違い(抜け・余分・弾き間違い・リズム)が並ぶ。J / K で順に見て、
   「提案を当てはめる(A)」「演奏どおり(O)」「不明(U)」で判定する。楽譜は後から「楽譜を指定…」でも指定できる。
   波形の上に、表示している時間に合わせた1段の楽譜が出て、楽譜の音符と演奏の音が線で結ばれる。楽譜の音符をクリックすると
   その音を選び、音を選ぶと楽譜の音符がオレンジになる。再生中は鳴っている音の音符が青くなる。ピアノロールと波形には小節の始めの紫の線と
   小節番号が出る(ページの形の楽譜はピアノロールの下に出る。境目はドラッグで動かせ、「ページの楽譜」で隠せる)。
   1段の楽譜の下には楽譜分析(局所の調・ローマ数字・機能・終止・句の頭)の帯が出る(「和声・句」で隠せる)。表示する推定
   (楽曲分析アプリが書いた楽譜ごとの TSV・ほかの手法)を選べ、「比べる」で2つを並べると違う所が赤くなる。帯は読むだけで、
   直すのは楽曲分析アプリ(`make analysis`、ポート 8767)。以前に帯で直した harmony.tsv が残っていれば「楽譜ごとの分析に移す」で
   output/score_analysis/ へ移せる
4. **直す**: ピアノロールで、ダブルクリックで追加、Delete で削除、ドラッグで移動(上下で音高)、右端で長さ。
   1つの音が2つに割れていたら、両方を選んで M(「音をつなぐ」)。照合の「余分」で前後に同じ音があるものは、つなぐ提案になる。
   「見落としの候補」を表示すると、モデルが落とした弱い音が点線で出る(ダブルクリックで受け入れ。
   正しいものは1割に満たないので、聞いて確かめた音だけにする)。ペダルは波形の下の帯で同じように直す。
   右の「操作」の欄は画面の場所ごとに分けてあり、マウスのある場所の欄が強調される
5. **録音に合わせて詰める**:
   - R(選んだ音)/ Shift+R(直した音すべて): 発音時刻・ベロシティ・離鍵を録音から自動で決め直す(再調整)。
     録音に手がかりがない音は赤い点線になり、置いた位置のまま残る
   - T(発音時刻の確認): 選んだ音の前後を、拡大した波形・スペクトログラム・候補の線で見て、クリックか ← → で直す。
     Enter で「今のままでよい」、. / , で次・前の音へ
   - ベロシティは右の欄に数値でも入れられる
6. **保存**: ⌘S。編集の記録は5秒ごとに自動でも保存される(MIDI は ⌘S のときだけ)
7. **書き出す**: 「書き出す ▾」から MIDI・合成音源(WAV)・共有用 HTML を好きな場所に書き出す。
   既定の名前は `<録音の名前>_annotated.mid`(合成音源は `_annotated_mix.wav`、共有用 HTML は `_annotated_view.html`)。
   同名のファイルがあれば「別名で書き出す / 上書き / 選び直す」を選ぶ。上書きできるのはこのアプリが前に書き出したファイルだけで、
   元からあるファイル(PEDB の Disklavier の MIDI など)は上書きできない
8. 必要なら、「採譜し直す…」でしきい値を変えて採譜し直す(直した音は残る)。「楽譜と比べる ↗」で楽譜と演奏の比較の画面を開く

キー操作の一覧は画面右の「操作」の欄。

### 処理の概要

```
録音 ──(WAV 以外は ffmpeg で WAV に)──> 採譜モデル(音符・ペダル: Transkun、手がかり: Kong)
          ──> 音符・ペダル・見落としの候補 + フレームごとの出力(model.npz に残す)
              (出発点の MIDI があれば、その音符・ペダルを最初の状態にする)
楽譜(任意)──> 照合 ──> 違いと、根拠つきの補正の提案
                          │
                          v
             人が判定・修正(ピアノロール・ペダル)
                          │
                          v
   再調整(refine.py: モデルの出力の発音の山を ±80ms で探して、発音時刻・ベロシティ・離鍵を決め直す)
   発音時刻の確認(onset_check.py: 波形・スペクトログラムと3つの手法の候補を見て、人が決める)
                          │
                          v
             保存(project.json + MIDI)/ 書き出し(MIDI・合成音源・共有用 HTML)
```

- 音符とペダルは `transcribe_to_midi.py` の既定と同じ Transkun。あわせて Kong も走らせ、フレームごとの出力を
  再調整・見落としの候補・提案の根拠に使う。以前の Kong だけのプロジェクトも開ける
- 採譜の時間: 42 秒の録音で、読み込みを含めて 11 秒、364 秒の録音で 50 秒(M2 Pro、mps。T65)。Kong の部分(mps): 録音の長さの約 6.5%(全 100 録音・229 分でモデルの部分が 14.5 分。96 秒の録音で約 7 秒、364 秒で約 21 秒)。
  mps では特徴量の STFT を torch.stft で求め、10 秒の区間を 16 ずつまとめる(T60。以前の 3.1 倍。結果は丸めの範囲で同じ。docs/development/mac_speed.md の 9.2)。
  環境変数 `KONG_STFT=conv`・`KONG_BATCH=8` で以前の方法に戻せる
- 楽譜の提案は自動では当てはめない(検証での正しさが、足す提案で最良 61%、消す提案で 56〜96% で、黙って直せる水準ではないため)
- 作業の単位は「プロジェクト」(`output/annotator/<名前>/`)。録音・楽譜・出発点の MIDI はここに複製して使い、元のファイルは書き換えない。
  人の修正・判定・確認は project.json に、処理条件と修正の件数は meta.json に残る
- 書き出しの既定の場所は元の録音の隣、名前の末尾は `_annotated`。元からあるファイルは上書きしない
- 人が確かめた発音時刻を集めると、候補の手法を評価できる(`scripts/transcribe/eval_onset_methods.py`、仕様の「発音時刻の候補の手法の評価」)
- 再生の MIDI の音は確認用の簡単な合成音(ペダルは反映しない)。楽譜の機能には music21 と verovio が必要

### 仕様

[docs/transcription/annotator_spec.md](docs/transcription/annotator_spec.md): 起動のオプション、プロジェクトのフォルダ、ファイルを書き換えない決まり、
開く(対応する形式・同じ録音の判定・出発点の MIDI とずれの推定)、採譜、修正(再調整・発音時刻の確認と記録の形)、
楽譜との照合と判定、保存、書き出し(既定の書き出し先・同名のとき)、採譜し直す(修正の引き継ぎの規則)、meta.json、API、
発音時刻の候補の手法の評価。

## 楽曲分析(GUI)

楽譜ごとの調・和声(ローマ数字・機能)・終止・句の頭を、ページの楽譜に重ねて見る画面。細かい決まりと API は
[docs/score_analysis/app_spec.md](docs/score_analysis/app_spec.md)。帯の上で直すと楽譜ごとの分析の TSV に人が直したファイルとして書く(T41)。
タブ(T56): **和声**(和音・調・機能・終止を見て直す)・**句**(句の頭を置く・消す・動かす。旋律の線)・**IDyOM**(T50: 流れごとの IC・エントロピーの線の段、
音符の IC の色分け、位置ごとの IC の平均の表、設定の表示。結果は `output/score_analysis/idyom/<組>/<楽譜名>.<流れ>.tsv`、読むだけ。BCMCL のコラールは `--dir BCMCL/Algorithm_D`)。
楽譜の選択・再生・取り消し/やり直し・テンポ・音量はタブの外で共通。タブは URL の #(`#harmony` `#phrase` `#idyom`)に入る。

```sh
make analysis                                  # または python3 scripts/score/analysis_app.py(ブラウザで http://127.0.0.1:8767/ が開く)
python3 scripts/score/analysis_app.py --dir ./data --methods output/score_analysis/methods
# --port 8767  --host  --no-open  --browser は採譜の GUI と同じ。--analysis 分析の TSV の置き場所  --expert 専門家の注釈の置き場所
# --idyom IDyOM の結果の置き場所(既定 <analysis>/idyom)  --chord-model (b') ha_direct の重み(既定 models/ha_direct_bcmcl.npz。和声のタブの判定の単位、T55)
```

- 楽譜: 上の一覧(PEDB の楽譜。★ は専門家の注釈のある曲)か、「選ぶ…」で --dir のフォルダから MusicXML(.xml / .musicxml / .mxl)
- 楽譜の各段の下に、どのタブでも上から 和音(ローマ数字。機能 T 青・S 緑・D 橙)・調(長調は黄、短調は紫。変わる所に名前)・
  終止(到着の位置の左に赤い札)・句(句の範囲と頭の { と番号)の帯が出る。今のタブで直す帯は太く、ほかは薄く読むだけ
- 推定はタブごとに選ぶ(和声のタブと句のタブで別々。人の修正 > 専門家の注釈 > 分析の TSV > 自動 > 手法ごとの結果。最初は先頭のもの)。
  「比べる」で 2 つ目を下の段に並べると、和声のタブでは調・ローマ数字が違う所が赤く片方だけの終止が赤い札、句のタブでは片方だけの句の頭が赤くなる。
  違う所は右の一覧からも移れる
- 帯をクリックすると和音(句のタブでは句)を、楽譜をクリックするとその位置を選ぶ。スペースで選んだ所から、Enter で選んだ和音(句のタブでは句)だけを
  合成音で鳴らす(テンポは楽譜の最初のテンポか 80。Esc で止める。← → で前後の和音・句の頭)
- 句のタブ: 選んだ位置に句の頭を置く・選んだ句の頭を消す・動かす(和音は分かれない)。句の一覧に長さと終わりの終止。旋律の線(上の輪郭)を符頭に出す
- リズムのタブ(T44、読むだけ): 帯の下に拍節の強さ・IMA・シンコペーションの段。音符をシンコペーション・IMA などで色分け。方法は docs/score_analysis/rhythm.md
- 手法のタブ(T44): 手法ごとの結果(methods/<手法>/)の一覧、この楽譜・全楽譜で作る(進み具合・止める)・消す、全楽譜の専門家の注釈との一致。
  人が直した結果は確かめてから上書き・削除(.bak)。ha_rule_e と外部の手法はコマンド(method_tsv.py)で作る
- 取り消し・やり直し(⌘Z・⌘⇧Z)は全体で 1 本。別のタブの修正を戻すときは、そのタブに切り替わる
- 専門家の注釈のある曲では、推定ごとの注釈との一致(scripts/score/compare_methods.py と同じ数え方)を右下の表で見られる(和声のタブは和声・終止、句のタブは句の頭)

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

## 演奏の分析(GUI)

楽譜上の情報(和声・句など)が演奏表現にどう反映されているかを見る。演奏のデータは直さない(読むだけで、何も書かない)。

```sh
python3 scripts/performance/performance_app.py   # 起動するとブラウザで http://127.0.0.1:8768/ が開く(make performance でも同じ)
# --port 8768  --host  --no-open  --browser は採譜の GUI と同じ
# --data PEDB のフォルダ、--projects 採譜の GUI のプロジェクトの場所(既定 output/annotator)、
# --analysis 楽曲分析の TSV の置き場所(既定 output/score_analysis)
```

- 演奏: PEDB の演奏(人手の対応付け match か、同時記録 MIDI を楽譜と自動で対応付け)、採譜の GUI のプロジェクトで保存した MIDI
  (<名前>.mid とプロジェクトの楽譜)、MIDI と楽譜のパス(録音は任意)。選んだ演奏は URL(`?perf=pedb:<演奏名>:match` など)に残る
- 楽曲分析: `<--analysis>/<楽譜のファイル名>.harmony.tsv`(scripts/score/analyze_harmony.py や採譜の GUI の「楽譜分析の TSV の書き出し」で作る)
  を読む。なければ和声・句の帯を出さない(自動推定はしない)
- 画面は採譜の GUI に近い横のタイムライン(時刻が横軸)。上から
  - 1段の楽譜: 楽譜の位置を、局所テンポの曲線で求めた予測の時刻に置く。音符と実際の発音を線で結ぶ(線の色はずれ)。
    弾かれなかった音は赤、音高の誤りは橙。音符をクリックするとその音へ移る
  - 和声・句の帯: 局所の調・ローマ数字(機能で色分け)・終止・句の頭(ロールにも破線)
  - IDyOM の帯(T50): 楽譜の音ごとの IC・エントロピー(旋律・バス・和声から選ぶ)を予測の発音の位置に。`--idyom`(既定 `<analysis>/idyom`)の結果があるときだけ(読むだけ)
  - MIDI ロール: 楽譜の音ごとに、予測の発音(紫の細い印)と実際の発音(棒)を線で結ぶ。棒の色はずれ
    (実際 − 予測 = note_table の timing_dev_ms。青 = 早い、橙 = 遅い、±60ms で飽和)、濃さはベロシティ。
    「色: ベロシティ」で velocity_z の濃さに切り替える。弾かれなかった音は赤い破線の枠、楽譜にない音・装飾の音は灰色の枠。
    音にマウスを重ねると、予測と実際の発音・ずれ・ベロシティ・局所テンポ・和音を下の行に出す
  - グラフ(T43): 局所テンポ・ずれと強さの点(役割で色分け)・音の間の伸び縮み・IDyOM の IC を、段ごとのチェックで出し入れ。
    上の「重ね描き」タブ(同じ曲の演奏を楽譜の拍で重ねる)と「分析」タブ(位置の区分ごとの箱ひげ・IDyOM との関係)は、音符ごとの表(`--tables`)を読む
- 予測の発音は note_table と同じ局所テンポの曲線(tempo.py の adaptive)の値。出来事のない位置(弾かれなかった音など)は曲線の点の間を直線で結ぶ
- 操作: ホイールで横に送る(ロールの上では縦)、⌘/Ctrl + ホイールで拡大縮小、Alt/⌥ + ホイールで音域、ドラッグで動かす、
  目盛りのクリックで再生位置、スペースで再生・停止、Home で頭へ。再生は演奏 MIDI の合成音と、録音のある演奏は録音
  (PEDB の録音は同時記録 MIDI より約 30〜60ms 早い一定のずれがあるが、補正しない)

## 開発管理(GUI)

開発の情報(工程表・各アプリの概要・評価の記録・CLAUDE.md の次の作業の候補)を一覧し、次の作業を決めやすくする画面。
文書が正本で、このアプリは読んで並べる。書くのは次の作業の候補への印と質問(docs/development/triage.json)だけ。概要は [docs/development/overview.md](docs/development/overview.md)。

```sh
make dev                                       # または python3 scripts/dev/dev_app.py(ブラウザで http://127.0.0.1:8769/ が開く)
# --port 8769  --host  --no-open  --browser は採譜の GUI と同じ。--root 読むリポジトリ(既定はこのリポジトリ)
```

- 左で画面を切り替える(数字キー 1〜6、R で読み直す)
  1. 全体: アプリごとの機能の数(済・作業中・予定・検討中)と主な数字(docs/README.md の状況の表)、最後に完了したタスク、未着手のタスク、ユーザーの決定、最近のコミット
  2. 次の作業を選ぶ: 予定・検討中の機能、作業記録の残した問題、概要の問題点・今後、CLAUDE.md の次の作業の候補、未着手のタスクを 1 つの表に。
     アプリ・種類・言葉で絞り込み、「判断が要る」(ユーザーの判断・後日検討 などを含む)だけも出せる。各行の ID は文の細かい直しでは変わらない。
     各行の「印・質問」で 採用・保留・やめる の印(取り消せる)と一言の理由、Claude への質問を付ける(docs/development/triage.json に書く。
     読み込んだ後に別の所で書かれていれば確かめる、1 世代前は triage.json.bak)。答えとタスクの ID は Claude が書き、画面に出る。
     印・質問で絞り込める(印なし・採用・保留・やめる・質問に答えがない・答えがある・採用したがタスクになっていない・元の候補が見つからない)。
     文書が変わって候補が消えた印は「元の候補が見つからない」として、印を付けたときの本文の写しで出す。全体の画面に「答えを待つ質問」などの数
  3. タスク: 工程表の表をアプリ別・状態別に。行を選ぶとその節(仕様・完了条件・作業記録)
  4. 手法と評価: 各アプリの概要の「4. 主な手法と評価」を手法ごとに、評価データ(TEST)を使った記録を横に
  5. 食い違いの検査: 完了したタスクの機能が概要で予定のまま、概要の最終更新より後のタスク、リンク切れ、docs/README.md の一覧にない文書、節のないタスク、完了条件の印の抜け
  6. 文書を読む: docs/・CLAUDE.md・README.md(リンクをたどれる。ほかのファイルは読めない)
- 文書の形(見出し・表の列)に頼る読み取りは src/dev_dashboard/sources.py に集めてある。形を変えたら `python -m pytest tests/test_dev_dashboard.py` で確かめる

## PEDB のファイルについて

- `*auto_match*.txt` の列: ID, 発音(秒), 離鍵(秒), 音名, 発音ベロシティ, 離鍵ベロシティ, チャンネル,
  対応状態(0=通常, 1=装飾音, -1=余分な音), 楽譜時刻(tick), 楽譜音ID, 誤り(0=正, 1=音高の誤り, 3=余分な音), 飛ばし。
  `//Missing` 行は演奏されなかった楽譜音。
- `*_fmt3x.txt`: `//TPQN` が四分音符あたりの tick 数。`//DuplicateOnsets` は2声部が共有する音(演奏は1回)。
- 録音(WAV)は同時記録MIDIより約30〜60ms早い一定のずれがある(時計の進みの違いは見られない)。

## 採譜の評価

Transkun V2 との比較は [docs/transcription/transkun_evaluation.md](docs/transcription/transkun_evaluation.md)(音の F1 0.990 対 Kong 0.959。採譜の基本は Transkun)。
下の表は Transkun を入れる前の3方式の比較。Kong の詳しい評価と改善の検討は [docs/transcription/kong_evaluation.md](docs/transcription/kong_evaluation.md)。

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
