# harmonic_analysis(Ju らの和音名のプログラム)を楽譜の和音の解析に使う(T53 の手順 1・2)

BCMCL(バッハのコラールの和音名のデータ)を作ったプログラム harmonic_analysis を、このリポジトリの外で動かし、
(1) BCMCL v1.0 が再現できるか、(2) 数字付き低音のない楽譜に使える道のどれがよいか、を確かめた(2026-12-04)。
手順 3(PEDB のバッハの 5 曲に当てる)と 4(楽曲分析アプリへの取り込み)は、この結果を見てユーザーが道を選んでから行う。

## 出典とライセンス

- Ju, Margot, McKay, Fujinaga (2020) "Automatic Chord Labelling: A Figured Bass Approach", DLfM 2020, pp. 27–31.
  数字付き低音(と楽譜の音)から和音名を付ける規則 Algorithm A〜D と、BCMCL を出したもの
- Ju, Howes, McKay, Condit-Schultz, Calvo-Zaragoza, Fujinaga (2019) "An Interactive Workflow for Generating Chord Labels for
  Homorhythmic Music in Symbolic Formats", ISMIR 2019, pp. 862–869.(非和声音の判定と和音の推定の DNN、Model 1〜3)
- Ju, Margot, McKay, Dahn, Fujinaga (2020) "Automatic Figured Bass Annotation Using the New Bach Chorales Figured Bass Dataset",
  ISMIR 2020, pp. 640–646.(数字付き低音の推定。BCFB)
- コード: https://github.com/juyaolongpaul/harmonic_analysis(**GPL-3**。最後の更新 2021-04-14、372ee8a)。リポジトリに入れない・写さない
- BCFB(サブモジュール Bach_chorale_FB、2b0684a): **CC BY 4.0**。BCMCL v1.0(https://github.com/juyaolongpaul/BCMCL、fe99000): **CC BY 4.0**
- 論文の PDF はリポジトリ直下の papers/(git の管理外)

## 置き場所と環境

すべてリポジトリの外。リポジトリの .venv・pyproject.toml・uv.lock には触れていない。

| もの | 場所 | 中身 |
|---|---|---|
| harmonic_analysis の clone | /Users/jun/git/A-Download/harmonic_analysis(リポジトリ直下のリンク `harmonic_analysis/`) | 書き換えない |
| BCMCL v1.0 | /Users/jun/git/B-Data/BCMCL(リンク `BCMCL/`) | 読むだけ |
| 規則を動かす環境 | /Users/jun/git/8-Claude/harmonic_analysis-env | Python 3.8.20(uv)、music21 5.1.0、mido 1.2.9、matplotlib 3.5.0、numpy 1.21.0、scipy 1.7.3、pandas 1.4.0、seaborn 0.11.1、pyparsing 2.4.7、python-dateutil 2.8.1 |
| 学習の道を作り直す環境 | /Users/jun/git/8-Claude/harmonic_analysis-env-ml | Python 3.12、numpy、scikit-learn 1.9.1 |
| 作業用のコピー | 使う人が決める(この記録では scratchpad の T53/work) | prepare_work.py が写す |

規則の環境の作り方:

```
uv venv --python 3.8 /Users/jun/git/8-Claude/harmonic_analysis-env
uv pip install --python /Users/jun/git/8-Claude/harmonic_analysis-env/bin/python \
  --only-binary numpy,matplotlib,kiwisolver,pillow,scipy,pandas \
  numpy==1.21.0 matplotlib==3.5.0 music21==5.1.0 mido==1.2.9 pyparsing==2.4.7 python-dateutil==2.8.1 \
  scipy==1.7.3 pandas==1.4.0 seaborn==0.11.1
uv venv --python 3.12 /Users/jun/git/8-Claude/harmonic_analysis-env-ml
uv pip install --python /Users/jun/git/8-Claude/harmonic_analysis-env-ml/bin/python numpy scikit-learn
```

- Python 3.8 にしたのは、コードが `xml.etree.cElementTree`(3.9 で削除)を使うため。music21 5.1.0 は requirements_cpu.txt の版のまま入った(ソースから組み立て)
- requirements_cpu.txt からずらした版: numpy 1.20.2 -> 1.21.0、matplotlib 3.4.0 -> 3.5.0(Apple Silicon の Python 3.8 向けの配布がある最も古い版)、
  scipy 1.1.0 -> 1.7.3、pandas 1.2.3 -> 1.4.0(同じ理由)。scipy・pandas・seaborn は code_snippet.py を読み込むためだけに要る(規則では使わない)
- TensorFlow 1.14・Keras 2.2.4 は入れていない(下の (b) の項)

## 動かし方(scripts/score/harmonic_analysis/)

| スクリプト | 環境 | すること |
|---|---|---|
| prepare_work.py | どれでも(標準ライブラリ) | clone から作業用のコピーを作る(.git・genos-corpus などを除く。37 MB) |
| run_rules.py | 規則の環境 | FB2lyrics.py の手順を __main__ と同じ順に呼ぶ(extract・align・A〜D、E)。matplotlib は Agg、plt.show は何もしない |
| slices.py | 規則の環境 | 切り口ごとの特徴量と数字付き低音の正解を JSON に書く((b')(c') の学習用。自作) |
| train_models.py | 学習の環境 | (b')(c') を学習してコラール単位の交差検証で予測する(自作) |
| write_fb.py | どれでも(標準ライブラリ) | (c') の推定した数字を歌詞の楽譜に書き戻す(規則に渡すため) |
| compare.py | どれでも(リポジトリの .venv でよい) | 再現の比較(reproduce)、和音名の比較(methods)、数字付き低音の比較(fb) |

```
W=<作業のフォルダ>; MX=$W/Bach_chorale_FB/FB_source/musicXML_master
python scripts/score/harmonic_analysis/prepare_work.py --src harmonic_analysis --work $W
<規則の環境>/bin/python scripts/score/harmonic_analysis/run_rules.py --work $W --steps extract,align,A,B,C,D,E
python scripts/score/harmonic_analysis/compare.py reproduce --ours $MX/BCMCL --ref BCMCL
<規則の環境>/bin/python scripts/score/harmonic_analysis/slices.py --work $W --out $W/slices
<学習の環境>/bin/python scripts/score/harmonic_analysis/train_models.py --slices $W/slices --ref BCMCL/Algorithm_D --out $W/ml
python scripts/score/harmonic_analysis/write_fb.py --work $W --slices $W/slices --pred $W/ml/c_fb --out $W/pred_fb
<規則の環境>/bin/python scripts/score/harmonic_analysis/run_rules.py --work $W --input $W/pred_fb --steps D
python scripts/score/harmonic_analysis/compare.py methods --ref BCMCL/Algorithm_D --xml E=$MX/BCMCL/Algorithm_E \
  --xml c=$W/pred_fb/BCMCL/Algorithm_D --pred b=$W/ml/b_direct
python scripts/score/harmonic_analysis/compare.py fb --slices $W/slices --pred $W/ml/c_fb
```

元のコードについて分かったこと:
- 作業のフォルダからの相対パスに書く(suspension.txt、Bach_chorale_FB/FB_source/translated_midi/、continuation.txt)。入力のフォルダにも
  *_lyric.xml・*_FB_align.xml、その下の BCMCL/ に結果を書く。元の clone を汚さないため作業用のコピーで動かした
- 対象の曲はファイル名で選ぶ(間奏つきの 12 曲・数字の少ない 5 曲・8.06・161.06 を除く一覧がコードの中にある)
- `lyrics_to_chordify(..., translate_chord='N')`(align)は、和音名がないので最後の統計で 0 で割って止まる(元の __main__ でも同じ)。
  *_FB_align.xml は書き終えた後なので、run_rules.py ではこの例外だけを無視した。A〜D は *_FB_align.xml を使わない(ファイル名で除く)
- 途中で MIDI(translated_midi/with_FB_as_lyrics/<ファイル名>.mid)を書いてすぐ読み直すので、同じ作業のフォルダで 2 つを同時に動かさない
  (この記録では (c') の D と E の確かめは 2 つ目の作業用のコピーで動かした)

## 1. 再現(BCMCL v1.0 との比較)

**BCMCL v1.0 は完全に再現できた。** 作業用のコピーで extract・align・A〜D を動かし(規則の環境、Mac の CPU で 1 つの Algorithm に約 9 分、
123 曲)、compare.py reproduce で比べた。

| | 曲(ここ / BCMCL) | 切り口の数が違う曲 | テキストの切り口の一致 | MusicXML の和音名の一致 | MusicXML の歌詞すべて(数字・食い違い・和音名)の一致 |
|---|---|---|---|---|---|
| Algorithm A | 123 / 123 | 0 | 9,331 / 9,331(100%) | 9,617 / 9,617(100%) | 9,617 / 9,617 |
| Algorithm B | 123 / 123 | 0 | 9,617 / 9,617(100%) | 9,617 / 9,617(100%) | 9,617 / 9,617 |
| Algorithm C | 123 / 123 | 0 | 9,617 / 9,617(100%) | 9,617 / 9,617(100%) | 9,617 / 9,617 |
| Algorithm D | 123 / 123 | 0 | 9,617 / 9,617(100%) | 9,617 / 9,617(100%) | 9,617 / 9,617 |

- 曲の数は 123(120 曲。10.07・38.06・177.05 が a/b の 2 版)。切り口の数 9,617 は DLfM 2020 の Table 1 と同じ。
  D で和音名が 2 つ以上の切り口は 471(2 つが 467、3 つが 4)で、Table 1 の「two chord interpretations 471(4.90%)」と合う
- A のテキストの切り口が 9,331 なのは、A は数字のない切り口に和音名を付けず、曲の頭の和音名のない切り口はテキストに入らないため(元のコードの仕様)
- MusicXML のファイルそのものは同じではない(書いた日付、属性の順、パートの ID など。music21 の書き出しの違い)。楽譜の音と切り口の歌詞は同じ

## 2. 数字付き低音のない道の比較

正解は BCMCL v1.0 の Algorithm D の和音名(切り口ごと。和音名のない切り口は直前を引き継ぐ。2 つある切り口はどちらかに合えば一致)。
和音名は music21 の書き方(根音 + 種類)で、異名同音はそろえた。「根音」は根音だけ、「三和音」は根音と三和音の種類
(長・短・減・増。七の和音は三和音に落とす: 7・M7 -> 長、m7 -> 短、/o7・o7 -> 減)、「完全」は七の和音の種類まで同じ。
転回形は和音名にないので問わない。

| 手法 | 数字付き低音 | 切り口 | 根音 | 三和音 | 完全 | 論文の数字(参考。基準もデータも違う) |
|---|---|---|---|---|---|---|
| (a) Algorithm E(規則、鳴っている音だけ) | 使わない | 9,617 | 85.8% | 83.4% | **74.8%** | なし(論文にない。コードの中で止めてある) |
| (b') 直接の和音名の DNN(作り直し、交差検証) | 使わない | 9,617 | 88.9% | 87.0% | **83.8%** | ISMIR 2019 の Model 3(DNN、PC12MOW1/2): 交差検証 89.0±2.0%、取り置きのテスト 87.9%(再学習 90.5%) |
| (c') 数字付き低音の推定 DNN -> Algorithm D(作り直し、交差検証) | 推定する | 9,617 | 89.3% | 87.7% | **84.8%** | 数字の推定は ISMIR 2020 の DNN 85.9±0.6%(和音名の数字はない) |
| (参考)バッハの数字 -> write_fb.py で書き直し -> Algorithm D | 使う(正解) | 9,617 | 98.7% | 98.3% | 97.4% | (c') の書き戻しで失う分の上限の目安 |
| (参考)BCMCL の Algorithm B | 使う | 9,617 | 93.9% | 93.9% | 93.7% | |
| (参考)BCMCL の Algorithm C | 使う | 9,617 | 99.8% | 99.8% | 99.8% | |
| (参考)BCMCL の Algorithm A | 使う | 9,617 | 63.6% | 63.3% | 62.7% | (数字のない切り口は直前の和音名を引き継ぐので低い) |

- 123 曲すべて。(b')(c') は 10 分割の交差検証で、各曲はその曲(と同じ組の曲)を学習に使っていないモデルで予測した
- 組: ソプラノの音程の列(同じ音の連続はまとめる)が difflib の比で 0.7 以上の曲と、a/b の版を同じ組にした。72 組(2 曲以上の組 29)。
  例: 135.06・153.05・244.15・244.44・244.54・244.62・248.05(「心から慕い」の旋律)が 1 組
- 論文の数字は正解も分け方も違う(ISMIR 2019 は Rameau の規則 + 人の修正の和音名・371 曲の版、ISMIR 2020 は数字付き低音の一致で、
  曲を旋律でまとめずに 80/10/10 に分けた)。並べたのは桁の確認のため
- かかった時間(Mac の CPU): (b') の学習と予測 341 秒(10 分割。12 の調に移して 1 分割 約 9.3 万例)、(c') 28 秒、
  (c') の予測した数字に Algorithm D を通すのに 513 秒、Algorithm E は 1,163 秒(123 曲)

### (a) Algorithm E

- `lyrics_to_chordify(False, True, False, path, no_instrument, algorithm_e=True)`。music21 の AardenEssen で曲全体の調を 1 つ推定し、
  切り口ごとに鳴っている音すべての低音からの音程を「数字」として作り、それを Algorithm C と同じ規則(掛留の判定を含む)で和音名にする。
  作り出した数字なので、根音位置の三和音を補う B の規則は使わず、掛留(4–3・7–6 など)は C の規則で扱う
- 動いた(エラーなし)。D と比べて、**根音は 85.8% 合うが、完全一致は 74.8%**。食い違いの多くは七の和音: E は通過音などの非和声音も
  和音の音に数えるので、七の和音(7・m7・M7・/o7)が D の 1.3 倍(E 2,816 対 D 1,804)、長三和音が少ない(E 4,291 対 D 5,161)。
  和音名が 2 つの切り口は 135(D は 471)
- 数字付き低音を本当に使っていないかの確認: 数字の歌詞と figured-bass の要素をすべて消した楽譜(write_fb.py に全部 0 の予測を渡して作った)で E を動かし直すと、
  9,617 切り口すべてで和音名が元の E と同じだった。E は数字付き低音を使っていない(歌詞の楽譜を入力にするのはファイル名で選ぶため)

### (b) 同梱の学習済みモデル(ISMIR 2019)と、作り直した (b')

**同梱の学習済みモデル(TensorFlow 1.14・Keras 2.2.4)は動かしていない。**
- TensorFlow 1.14/1.15 の配布は Python 3.7 まで(3.8 向けはない)。Apple Silicon 向けはないので x86_64 の Python 3.7 を Rosetta で使う案だったが、
  uv(0.13.12)が出せる macOS x86_64 の CPython は 3.8.9〜3.9.1 だけで、3.7 はどの版もない(`uv python list --all-platforms --all-versions`)。
  ほかの道: x86_64 の Miniforge/conda で Python 3.7、Docker(linux/amd64 の python:3.7)、h5py で重みを読み numpy で順に計算する(3 層 300 の全結合なので短い)。
  どれも試していない(この道は必須ではないと指示されていたので止めた)。環境 harmonic_analysis-env-tf1 は作っていない
- 試す意味が小さい理由: 同梱のモデル(ML_result/ISMIR2019/MODEL の 3 つ。名前に `training264_39`)は ISMIR 2019 の 371 曲の版のうち
  取り置きの 39 曲(main.py の一覧、Riemenschneider の番号)以外で学習したもの。BCFB の reference_table.csv の「Breitkopf Number」で
  BCMCL の 123 曲を対応させると(番号の付け方が同じとみなした概算)、**取り置きに入るのは 11 曲(113.08、14.05、140.07、177.05a/b、244.40、244.44、
  248.05、248.33、488、506)だけで、93 曲は学習側、19 曲は 371 曲にない**。正解の和音名も BCMCL(数字付き低音から)ではなく
  Rameau の規則 + 人の修正(ISMIR 2019 の「maximally harmonic」の流儀)なので、D との一致は流儀の違いも含む。
  入力は曲を C 長調・イ短調に移して符号化する(AardenEssen で調を推定)ので、移し方も合わせる必要がある
- 代わりに **(b') を作り直した**(train_models.py)。ISMIR 2019 の Model 3(direct harmonic analysis)と同じ考え方:
  入力は PC12(鳴っている音高クラス)+ O(新しく鳴った音高クラス 12)+ M(小節の頭・拍の頭・拍の裏の 3)に、低音の音高クラス 12 を足し、
  前後 1 つの切り口を並べた W1(3 × 39 = 117 次元)。論文の PC12MOW1 に低音を足した形(論文は低音を入力にしていない)。
  出力は和音名(根音 × 種類)の多クラス。DNN は論文と同じく隠れ層 300 × 3・Adam(scikit-learn の MLPClassifier、検証 10% で早めに止める)。
  論文は曲を C/Am に移して学習したが、ここでは調を推定せず 12 の調すべてに移して増やした(推定の誤りを持ち込まないため)。
  正解は BCMCL の Algorithm D(2 つあれば 1 つ目)。非和声音を先に判定する Model 1・2 と、多数決(CAVote 93.5%)は作っていない
- 結果は上の表: 完全 83.8%、根音 88.9%。交差検証の分け方は曲を旋律でまとめた 10 分割なので、学習との重なりはない

### (c) 数字付き低音の推定 -> 規則(作り直した (c'))

- **作り直した (c')**(slices.py・train_models.py・write_fb.py)。ISMIR 2020 の 3.3 節と同じ符号化:
  入力は切り口ごとに 低音からの音程類(12。0 は低音が上の声部で重なるとき)・新しく鳴った音の音程類(12)・拍(小節の頭・拍の頭・拍の裏の 3)
  の 27 次元を前後 1 つずつ並べた 81 次元。出力は数字が示す音の低音からの半音数(12 の多ラベル)。正解は BCFB のバッハの数字を、
  鳴っている音の単音程の数と照らして半音数にしたもの(臨時記号だけの数字は 3 度)。DNN は論文と同じ 300 × 3・Adam・二値の交差エントロピー
- 数字の推定の精度(compare.py fb、9,617 切り口): **完全一致 77.2%、省ける数字を除いた一致 85.9%**(バッハが数字を付けた 4,397 切り口だけでは
  65.6% / 78.7%)。ビットごとの適合率 0.80・再現率 0.72(F1 0.76)。論文の DNN は 85.9±0.6%(論文の 3.2.2 節の「同じ意味の数字」の基準)。
  ここの「省ける数字を除いた一致」はその基準のまね(3 は 4 がなく臨時記号もなければ省く、5 は 6 がなく臨時記号もなければ省く、
  6 は 4 と 3・4 と 2 と一緒なら省く。論文の 6–5 の解決や 8 の規則は入れていない)なので、近いが同じではない
- 推定した半音数を数字に戻す(write_fb.py): 鳴っている音の綴りから単音程の数を求め、調号から外れた音には臨時記号を付ける
  (3 度は臨時記号だけ)。2 度は 4 度と一緒なら 2、そうでなければ 9。これを extract_FB_as_lyrics と同じ形の歌詞(数字+長さ)で
  低音の音に書き、元の数字(歌詞と figured-bass の要素)は消して、Algorithm D に渡した
- 書き戻しで失う分: バッハの数字そのものを同じ道(半音数 -> write_fb.py -> D)に通すと、D との完全一致は 97.4%。
  残りの 2.6% は、延長線(数字の後の _)・8 の数字・数字の綴り(6 と #6 など)を半音数にしたときに落ちる情報と、低音の音の頭でない切り口の扱い
- (c') の入力の楽譜からは元の数字(歌詞と figured-bass の要素)を消してある。消し忘れの影響がないことは、要素を消す前に作った版でも
  和音名がまったく同じ数字(84.8%)だったことで確かめた
- 和音名の結果は上の表: **完全 84.8%、三和音 87.7%、根音 89.3%**。(b') とほぼ同じで、(a) より 10 ポイント高い
- (c) を元のコード(main_FB.py)で学習する道は試していない。元のコードは TensorFlow 1 が要り、学習済みの数字の推定のモデルは同梱されていない
  (ML_result/Bach_o_FB はない)。作り直した (c') が同じ考え方で、論文と同じ程度の精度(85.9% 対 85.9%)なので、元のコードで学習し直す必要は小さい

## 3. 手順 3 の下調べ: PEDB のバッハの楽譜を声部ごとのパートに分けるとき

楽譜(MusicXML)を読むだけで調べた(標準ライブラリで パート・段・voice ごとの音・和音・休符を数えた。どこにもコピーしていない)。

| 楽譜 | 拍子 | パート | voice(段) | 音 / 和音の 2 番目以降の音 / 休符 |
|---|---|---|---|---|
| bac-inv001 | 4/4 | 1 パート 2 段 | 1(上段)、2(下段) | 243 / 2 / 12、221 / 0 / 7 |
| bac-inv002 | 4/4 | 1 パート 2 段 | 1(上段)、2(下段、全休符 2 つだけ)、3(下段) | 340 / 0 / 6、0 / 0 / 2、316 / 0 / 6 |
| bac-inv008 | 3/4 | 1 パート 2 段 | 1(上段)、2(下段) | 295 / 2 / 6、301 / 0 / 5(全休符 1) |
| bac-inv015 | 4/4 | 1 パート 2 段 | 1(上段)、2(下段) | 262 / 0 / 5、216 / 0 / 8 |
| bac-wtc101-p | 4/4 | 1 パート 2 段 | 1(上段。7 音は下段へ渡る)、2(下段)、3(下段) | 413 / 2 / 66、135 / 0 / 66、67 / 0 / 0 |

問題になりそうな点:
- **パートの分け方**: harmonic_analysis は「1 パート = 1 声部、最後のパートが低音」を前提にする(get_pitch_class_for_four_voice は
  パートごとに拍の位置の音を探す。Algorithm E は低音のパートが休みの切り口を飛ばす)。PEDB は 1 パート 2 段なので、
  voice ごとのパートに分け、低音の voice を最後に置く。voice の番号は楽譜ごとに違う(inv002 の下段は voice 3 で、voice 2 は全休符だけ)ので、
  「音のある voice を平均の音高の高い順に並べる」のように中身で決める
- **和音**: 終わりの和音などに和音の 2 番目以降の音(chord)がある(inv001・inv008・wtc101 で 2 つずつ)。
  1 声部 1 音の前提に合わないので、分けるときに 1 音だけ残すか、別のパートにする
- **声部の途中の休み**: インヴェンションは片方の声部が休む所(曲の頭の入りなど。inv001 の下段は休符 7)があり、そこでは 1 声だけになる。
  Algorithm E は低音のパートが休符の切り口に和音名を付けない(BCMCL の約束では直前を引き継ぐが、曲の頭で低音が入る前は和音名がない)
- **2 声の切り口**: 2 声では切り口の音が 1〜2 音しかない。規則も学習した道も 4 声のコラールの響き(3〜4 音)を前提にしているので、
  三和音の構成音がそろう切り口が少ない。拍や小節で音を集めてまとめる(手順 3 の仕様の「必要なら拍や和声の変わり目でまとめる」)が要る見込み
- **平均律 1 番の前奏曲**: 分散和音(上段 voice 1 の 16 分音符と、下段 voice 2・3 の保持音)。休符が voice 1・2 に 66 ずつある
  (各半小節の頭の休み)。新しい音ごとの切り口では 1 音ずつの切り口が多く、保持された音を含めるかで響きが変わる。
  半小節ごとにまとめれば和音名の単位として意味がある見込み
- **声部の交差**: 元のコードは交差を避けるため最後のパートを 1 オクターブ下げてから chordify する。インヴェンションで下の声部が
  上の声部より高くなる所があると、最低音と「最後のパート = 低音」が食い違う(交差の有無はまだ数えていない)


## 4. どの道を使うか(2026-12-10 の決定: (b') を主、(a) を物差し)

判断の材料:
- 精度(BCMCL の D との完全一致): (c') 84.8% ≒ (b') 83.8% > (a) 74.8%。根音だけなら 89.3% ≒ 88.9% > 85.8%
- (a) Algorithm E: 学習が要らず、元のコードをそのまま使える(規則の環境だけ)。和音名は「鳴っている音すべて」に近く、七の和音が多く出る。
  4 声のパート分けが前提で、低音のパートが休む切り口には和音名が付かない。1 曲に約 10 秒(123 曲で 19 分)
- (b') 直接の和音名: 今の Python で動き、学習も予測も速い(10 分割で 6 分)。正解の流儀(D)をそのまま学ぶ。入力は音高クラスだけなので、
  パートの分け方に左右されにくい(低音は最低音)。ただし 4 声のコラールで学習したので、2 声のインヴェンションや分散和音では響きの分布が違う
- (c') 数字付き低音 -> 規則: 和音名は D の規則で付くので、掛留・非和声音の扱いが D と同じ流儀になり、途中の数字も見られる(説明しやすい)。
  ただし規則の部分は元のコード(Python 3.8 + music21 5.1、GPL)を通すので、規則の環境と 4 声のパート分けが要る
- (c) を元のコードで学習し直す必要: 小さい(上の (c) の項)。(b) の同梱のモデルは、BCMCL の曲の大半を学習に使っていて正解の流儀も違うので、
  BCMCL での比較には向かない。新しい曲に使う価値はあるが、TensorFlow 1 の環境(conda か Docker)が要る

勧め(2026-12-10 にユーザーが採った): **(b') を主に、(a) を比べる物差しに**するのがよいと考える。理由は、(b')(c') の精度はほぼ同じで、(b') は
今の Python だけで動き、GPL のコードを通さず、パート分けの前提が弱いから。D と同じ流儀の掛留の扱いや数字の説明が欲しいときは (c') を足す。
どの道でも、PEDB の 2 声のインヴェンションと前奏曲は学習・規則の前提(4 声のコラール)から外れるので、手順 3 で拍・半小節にまとめるかを確かめる。
なお (b')(c') の学習のコードはリポジトリの scripts/ にあるが、動かす環境(scikit-learn・music21 5.1)はリポジトリの依存に入れていない。
楽曲分析アプリに取り込むなら、(b') を score_analysis に入れる(scikit-learn を依存に足すか、学習した重みを numpy で読む)かを決める必要がある
