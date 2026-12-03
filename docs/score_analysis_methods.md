# 和声・調・句の推定の既存手法(T34 の調査)

楽譜(MusicXML)から局所の調・和声(ローマ数字・機能)・終止・句の境界を推定する既存の手法を調べ、自作(T31・T32)と並べた。
調べたのは 2026-12-03。**外部のコード・学習済みの重みは取得も実行もしていない**(ユーザーの決定。論文・リポジトリの説明・README・
PyPI のページだけを読んだ)。数字はすべて出典の論文・ページのもので、このリポジトリで測ったものではない(自作の行を除く)。
試す手法はユーザーが選ぶ(最後の節の選択肢)。

## 数字を読むときの注意

- **評価データが違うので、公開の数字どうし、また自作の数字とは直接比べられない。** 公開の数字の多くは
  BPS(ベートーヴェンのピアノ・ソナタの第 1 楽章 32 曲。Chen & Su)か、AugmentedNet の「Full」テスト集合(約 56 曲。
  ABC・BPS・HaydnSun・TAVERN・When in Rome・WTC から)。自作は DCML の注釈のある PEDB の 5 曲(TEST)
- **基準も違う。** 公開の数字は 32 分音符ごとの時間の割合(CSR)で、「RN」は調・音度・和音の型・転回形がすべて合うこと
  (例: [ChordGNN の論文](https://arxiv.org/abs/2307.03544) の Table 1)。自作の「ローマ数字」は調・根音・三和音の型が合うことで、
  **転回形と七の音を問わない**ので、公開の RN より甘い。調(局所の調)と根音はほぼ同じ基準
- **学習データとの重なり。** 深層学習の手法の学習データには DCML の注釈(モーツァルトのソナタ、ベートーヴェンのソナタ、
  19 世紀のピアノ曲)や BPS が入っている。自作の TEST の曲(K.331 第 1 楽章、悲愴の第 1 楽章 = BPS の 1 曲、マズルカなど)が
  その学習データに入っていれば、その手法をこの TEST で測った数字は高く出る。外部の手法を TEST で測るときは、
  その手法の学習・テストの分け方を確かめ、学習に入っていた曲は別に数える
- 同じ基準で比べるには、外部の手法の結果を `scripts/score/method_tsv.py` で共通の TSV にし、`scripts/score/compare_methods.py`
  で測る(下の「比べる仕組み」)

## 和声(ローマ数字・機能)と局所の調

| 手法 | 入力 | 出力 | 公開の評価(調 / 根音 / RN、%) | 評価のデータ | ライセンス | 依存と重さ | Python の版 | 保守 | Mac |
|---|---|---|---|---|---|---|---|---|---|
| **自作**(T31、harmony.py) | MusicXML | 局所の調、ローマ数字、機能 T/S/D、終止 | 70.3 / 76.6 / 53.3(RN は転回形を問わない) | DCML の注釈の PEDB 5 曲(TEST)[^own] | リポジトリと同じ | numpy だけ。1 曲 0.1 秒程度 | 3.12(今の環境) | 自作 | 動く |
| AugmentedNet(Nápoles López ら 2021) | MusicXML | 注釈つき MusicXML と、時間の格子ごとの予測の CSV(局所の調・音度・型・転回形・根音・RN) | Full: 82.9 / 83.0 / 46.4、BPS: 85.0 / 84.4 / 45.4 [^augnet][^chordgnn] | Full、BPS | MIT [^augnet] | TensorFlow 2.5.0、numpy 1.19.5、music21 6.7.1 などを版の固定で(requirements.txt)[^augreq] | TF 2.5 の固定から 3.9 以前の見込み(未確認) | 787 コミット。v1.9.1 を推奨と README。Sibelius などで使われている [^augnet] | TF 2.5 は Apple Silicon 用の配布がない見込み。Docker / Colab / x86 の環境が要りそう(未確認) |
| ChordGNN(Karystinaios & Widmer 2023) | MusicXML など(partitura が読めるもの) | RN の注釈を足した MusicXML | Full: 81.3 / 84.9 / 51.8、BPS: 82.0 / 82.5 / 49.1(後処理あり)[^chordgnn] | Full、BPS | MIT [^chordgnnrepo] | PyTorch 1.12、torch_scatter、partitura、pytorch_lightning、wandb など [^chordgnnreq] | 3.8(README の例)[^chordgnnrepo] | **アーカイブ済み**(読むだけ。14 コミット)[^chordgnnrepo]。後継は AnalysisGNN | CPU 版の手順はある。古い torch なので未確認 |
| RNBert(Sailor 2024) | 楽譜を OctupleMIDI に変換(音名の綴りなし) | 局所の調(綴りなし)・音度・型・転回形 | AugmentedNet と同じデータ: 82.5 / - / 57.4(RN に根音を含む)。全データで学習: 調 82.3、RN 62.4(根音を含まない)[^rnbert] | AugmentedNet v1 の分け方、全データ(1,404 曲) | ページに記載なし [^rnbertrepo] | fairseq、MusicBERT の重み(別に入手)、git の副モジュール 4 つ [^rnbertrepo] | 3.8(fairseq のため)と 3.11 以上(データ作り)の 2 つの環境 [^rnbertrepo] | 42 コミット。**新しい楽譜に使う手順・学習済みの重みの公開の記載がない** [^rnbertrepo] | 未確認 |
| AnalysisGNN(Karystinaios ら 2025) | partitura が読めるもの(MusicXML など) | 音符ごとに 20 の項目: 局所の調・RN・終止・**句**・節の境界・非和声音など。CSV | RN: AugmentedNet のテスト集合で 53.0(同じ表で AugmentedNet 46.4、RNBert 57.4)。DLC で RN 51.6 [^agnn] | AugmentedNet、DLC(Distant Listening Corpus、1,266 曲) | MIT [^agnnrepo] | PyTorch(例は 2.5.0)、PyG(pyg-lib)、graphmuse、partitura。重みは W&B / Hugging Face から自動で取得 [^agnnrepo] | 記載なし | 120 コミット。README に「作成中」。2026 年の改良版(MusicBERT との組み合わせ、対話的な修正)がある [^agnnrepo][^interactive] | torch は MPS / CPU で動く。pyg-lib の macOS 用の配布は未確認 |
| music21(Cuthbert ら) | MusicXML など | 調(全体、窓ごと、小節ごとの floatingKey)。和音とその調からローマ数字(romanNumeralFromChord)。**楽譜全体の自動のローマ数字分析はない** [^m21roman][^m21key] | 公開の数字なし(自分で組み立てて測る) | - | BSD-3-Clause [^m21pypi] | すでに `score` の任意の依存にある(uv.lock に 9.9.2 と 10.5.2) | 10.5.2 は 3.11 以上 [^m21pypi] | 活発(10.5.2 は 2026-10-28)[^m21pypi] | 動く(今の環境で使っている) |
| partitura(CPJKU) | MusicXML、MEI、kern、MIDI | 調の推定(曲全体の 1 つ、Krumhansl のプロファイル)、音名の綴り(ps13)、声部分離(Chew & Wu)、調性の緊張 [^partdoc] | 調は公開の数字なし | - | Apache-2.0 [^partpypi] | numpy、scipy など(pip で自動) | 3.10 以上(1.9.0、2026-05-25)[^partpypi] | 2,614 コミット、活発 [^partrepo] | 動く見込み(純 Python) |
| Melisma(Temperley & Sleator) | 音のリスト(音高・始まり・終わり)か MIDI | 拍節・句(Grouper)・声部・和声・調・音名の綴り [^melisma] | 調・和声は未確認 | - | ページに記載なし [^melisma] | C のプログラム(UNIX) | - | 2003 年の版が最後 [^melisma] | ビルドすれば動く見込み(未確認) |
| Humdrum Toolkit | **kern(Humdrum の形) | `key`(Krumhansl の方法で 1 つの調)、`patt`(型の検索)など [^humkey][^humpatt] | - | - | GitHub のページに記載なし [^humrepo] | awk と C、make でビルド [^humrepo] | - | 195 コミット [^humrepo] | Xcode のコマンドラインツールで動く(README)[^humrepo] |

- 機能(T / S / D)を直接出す手法は見つからなかった。どの手法でも、ローマ数字と調から自作の `harmony.function_of` で決める
- 終止を出すのは自作と AnalysisGNN だけ(下の節)
- 古い手法として Micchi ら(2020)と Chen & Su の Harmony Transformer(CSM-T、2021)の BPS での数字が ChordGNN の論文にある
  (Micchi: 調 82.9・RN 42.8、CSM-T: 調 69.4・根音 75.4・RN 45.9)[^chordgnn]。どちらも上の手法より古く、ここでは候補にしない

## 終止

| 手法 | 出力 | 公開の評価 | 評価のデータ | 備考 |
|---|---|---|---|---|
| **自作**(T31) | PAC / IAC / HC / DC の位置 | 適合率 42%・再現率 55%(1.5 拍以内)。種類の一致 20/26、HC の再現率 4/13 [^own] | DCML の注釈の PEDB 5 曲(TEST) | 句を使う選び方(T32)は 38% / 40% で既定にしていない |
| AnalysisGNN | 音符ごとの終止の有無と種類 | DLC で macro F1 0.558。複数のコーパスで 0.497(GraphMuse 0.516)[^agnn] | DLC ほか | 和声・句と同時に出る |
| Karystinaios & Widmer 2022(GNN) | 音符ごとの終止(PAC / rIAC / HC) | 拍の単位の F1: バッハのフーガの PAC 0.80(事前学習あり)、ハイドンの弦楽四重奏の HC 0.41 [^cadet] | WTC 第 1 巻のフーガ 24 曲、ハイドン・モーツァルトの弦楽四重奏 | AnalysisGNN の前身。コード: manoskary/cadet [^cadet] |

## 句(フレーズ)の境界

| 手法 | 入力 | 公開の評価 | 評価のデータ | ライセンス・依存 | 備考 |
|---|---|---|---|---|---|
| **自作**(T32、phrase.py) | MusicXML(多声。上段の上の輪郭を旋律とする) | 句の頭の適合率 41%・再現率 50%(1 拍以内)、1 小節以内なら 47% / 58% [^own] | DCML の { の印、PEDB 5 曲(TEST) | numpy だけ | 終止の候補・拍節・旋律の戻りも手がかり |
| Grouper(Temperley、Melisma の一部) | 単旋律 | F1 0.66(適合率 0.71・再現率 0.62)[^pearce] | Essen 民謡 1,705 曲(単旋律、注釈の境界) | C(Melisma) | 手がかりは休み・拍節の並行・句の長さ [^pearce] |
| LBDM(Cambouropoulos 2001) | 単旋律 | F1 0.63(0.70・0.60)[^pearce] | 同上 | 論文の式だけ(数十行で書ける) | 音高・打鍵の間隔・休みの変化と近さ |
| IDyOM(Pearce) | 単旋律(多声は skyline で旋律を取り出す) | F1 0.58(0.76・0.50)[^pearce] | 同上 | GPL-3.0、Common Lisp(SBCL)と SQLite。v1.8(2026-09-21)[^idyom] | 予測の情報量の山を境界とする。学習は教師なし |
| 上の組み合わせ(Pearce ら 2008) | 単旋律 | F1 0.66(0.87・0.56)[^pearce] | 同上 | - | ロジスティック回帰で 4 つの手法を組み合わせ |
| deepGTTM-I(浜中 2016) | 単旋律 | F 値 0.799(ATTA 0.690、σGTTMII 0.783)[^deepgttm] | GTTM データベースの 300 曲のうち 100 曲(8 小節程度の旋律) | 公開の記載なし | GTTM の局所的グルーピング境界。表の列名の「再現率 P・適合率 R」は入れ違いと思われる |
| AnalysisGNN | 多声(MusicXML など) | 句の macro F1 0.742 [^agnn] | DLC | MIT、PyTorch + PyG | 多声のピアノ曲で句を出す手法はこれだけ |

- 単旋律の手法(Grouper・LBDM・IDyOM・GTTM 系)の数字は民謡や短い旋律のもので、ピアノ曲の句(DCML の注釈)とは条件がかなり違う。
  ピアノ曲に使うには旋律の取り出し(声部分離。partitura の estimate_voices など)が先に要る
- 自作の phrase.py はすでに Grouper・LBDM と同じ種類の手がかり(休み・打鍵の間隔・句の長さ)を使っている

## 関連する手法(今後の候補。反復する型・主題・構造)

和声・調・句とは別の主題だが、句の境界の手がかり(繰り返す音型)や、インヴェンション・フーガの構造の分析に使えるもの。

| 名前 | 内容 | ライセンス・依存 | 保守 | 使い道の見込み |
|---|---|---|---|---|
| OMNISIA(Meredith) | 点集合の型の発見: SIA、SIATEC、COSIATEC(既定)、SIATECCompress、Forth、RecurSIA。多声の楽譜から、平行移動で繰り返す型(主題・動機)と出現の位置を出す [^omnisiamml] | GPL-3.0、Java(Eclipse、Processing)。入力は OPND の点集合と MIDI など [^omnisiamml] | chromamorph/omnisia(277 コミット、版 20261001)[^omnisia]。ユーザーの挙げた dave-meredith/omnisia の URL は 404 で、同じ作者のこのリポジトリと思われる | 繰り返す型の頭を句の頭の候補に加える。インヴェンションの主題の出現 |
| Humdrum の `patt` など | 自分で書いた型(正規表現の並び)を kern の楽譜から探す [^humpatt] | 上の表 | 上の表 | 型が分かっているときの検索。自動の発見ではない |
| Algomus の注釈のデータ | バッハの平均律第 1 巻のフーガ 24 曲とショスタコーヴィチのフーガ 12 曲の主題(S)・対主題(CS、CS2)・終止・保続音(1000 以上のラベル)。モーツァルトの弦楽四重奏 32 楽章のソナタ形式と終止など。形式は .dez(JSON)と古い .ref [^algomus] | ODbL(内容は DbCL)[^algomus] | GitLab の algomus-data | フーガの主題・終止の正解として。**インヴェンションの注釈はない**(README に記載なし)。ストレッタのラベルも記載なし |

## 比べる仕組み(作ったもの)

- `scripts/score/method_tsv.py`: 手法ごとの結果を共通の TSV(T31 の形。`harmony.read` で読める)にして
  `output/score_analysis/methods/<手法>/<楽譜名>.harmony.tsv` に書く(T36 の画面で切り替えて見る場所)。頭に「# 手法: …」の行。
  人が直したファイルは上書きしない(T31 と同じ auto-sha1 の約束)
  - 自作: `auto`(T31 の終止)と `auto-phrase-cadence`(T32 の試み)
  - **外部の手法の入口**: 別の環境で動かした結果を「ラベルの表」(TSV / CSV。位置は bar と beat か offset、key、roman、
    任意で cadence・phrase)にして `method_tsv.py <手法名> --result <ファイルかフォルダ> 楽譜.xml` で読む。
    手法ごとの出力(AugmentedNet の CSV、AnalysisGNN の CSV、ChordGNN の MusicXML など)からラベルの表への変換は、
    手法を選んだときに `CONVERTERS` に関数を 1 つ足す(列の決まり・ローマ数字の書き方はスクリプトの頭の説明)。
    ローマ数字の書き方の違い(短調の vii の扱い、増六の和音、Cad64 など)は変換の関数でそろえる
- `scripts/score/compare_methods.py`: `methods/` の下のすべての手法を、DCML の注釈で同じ基準(調・根音・ローマ数字・終止・句の頭。
  eval_harmony.py と同じ)で、手法ごと・曲ごと・DEV / TEST の合計で並べる(`--tsv` で表も書く)。根音と和音の型は TSV のローマ数字と
  調から求める(外部の手法と同じ条件にするため)。注釈の読み込みは `score_analysis/expert.py` の load_dcml(T37 で、
  eval_harmony.py から写したものを置き換えた)。専門家の注釈を `methods/expert/` に置けば、変換の確かめ(100% 近くになるはず)にも使える

自作の 2 つで動かした結果(eval_harmony.py の数字と一致することを確かめた。新しく調整はしていない):

| 手法 | TEST 調 | 根音 | ローマ数字 | 終止 適合率 / 再現率 | 句の頭 適合率 / 再現率 |
|---|---|---|---|---|---|
| auto | 70.3% | 76.6% | 53.3% | 41.9% / 55.3% | 40.7% / 50.0% |
| auto-phrase-cadence | 70.3% | 76.6% | 53.3% | 38.0% / 40.4% | 40.7% / 50.0% |

## 物差しの手法: LBDM と music21(T37)

T34 の推奨の 3。依存を増やさずに書ける既存の手法を、自作(auto)と同じ基準で比べた。実装は `scripts/score/baseline_methods.py`
(score_analysis には入れていない)。`method_tsv.py lbdm | music21 | music21-simple` で TSV に書き、`compare_methods.py` で比べる。
数字は 2026-12-03 のもの。

### 方法

**LBDM**(句の頭だけ。`lbdm`): Cambouropoulos (2001) の Local Boundary Detection Model を、Pearce, Müllensiefen & Wiggins (2008)
の 2.2 節の書き方のとおりに numpy で書いた(外部のコードは使っていない)[^pearce][^lbdm]。

- 旋律の線: 自作の句(T32)と同じ `phrase.melody`(上段の上の輪郭。伸ばした旋律の下で動く内声は除く。上段が 1 小節以上休む所は
  全段の上の輪郭)。ピアノ曲の多声から 1 本の線を取り出すこの段階は論文にはない(論文は単旋律)
- 隣り合う音の間の 3 つの間隔の列 x_i: 音高(半音の差の絶対値)、打鍵の間隔(IOI)、休み(前の音の終わりから次の音の始まりまで)
- 変化の度合い r_{i,i+1} = |x_i − x_{i+1}| / (x_i + x_{i+1})(和が 0 なら 0)、境界の強さ s_i = x_i × (r_{i−1,i} + r_{i,i+1})
- 列ごとに最大値で割って 0〜1 にし、重み 音高 0.25・IOI 0.5・休み 0.25 で足す(重みは論文の値)
- 句の頭の選び方: Pearce ら (2008) の Simple Picker(S_n ≥ S_{n+1}、S_n > S_{n−1}、S_n が前の値の線形の重みつきの
  平均 + k × 標準偏差を超える)。論文の標準偏差の式は書き方が崩れているので、普通の重みつきの標準偏差にした。
  加えて、最小の間隔(この間隔より近い境界は強い方だけ残す)を足した(ピアノ曲の上の輪郭は細かく動き、境界が多すぎるため)
- 調整(DEV の bet-snt008-2 だけ、句の頭 4 つ): k ∈ {0.5, 1, …, 4} × 最小の間隔 ∈ {0, 1, 2, 4 小節} の格子。
  F 値が最も高い k = 0.5・最小の間隔 4 小節(DEV で 2/7 一致、F 0.36。k = 1 と同点で、Pearce ら が LBDM に使った 0.5 を選んだ)。
  最小の間隔なしでは k = 0.5 で予測 23(一致 3)と多すぎた。DEV の句の頭が 4 つしかないので、この選び方は粗い

**music21**(調・和声だけ。`music21` と `music21-simple`): music21 10.5.2 の機能だけで組み立てた。

- 局所の調: `analysis.floatingKey.KeyAnalyzer`(小節ごとの調の推定(music21 の既定の 'key' の解析)を前後 windowSize 小節で
  滑らかにする)。windowSize は DEV で {1, 2, 3, 4, 6, 8, 12, 16} を比べ、3 以上で同じ(調 72.2%)だったので music21 の既定の 4
- 拍ごとの和音: `score.chordify()` の和音を拍(x/4 は四分音符、複合拍子は付点四分音符、x/2 は二分音符)ごとに 1 つの和音にまとめ、
  `roman.romanNumeralFromChord(和音, その小節の調)` でローマ数字にする。音のない拍は N
  - `music21`(既定のまま): 拍の中で鳴るすべての音(非和声音もそのまま)
  - `music21-simple`(簡単な工夫): 拍の頭で鳴っている音(打つ音と前から伸びる音)と、拍の半分以上鳴る音だけ
- ローマ数字の書き方はこのリポジトリにそろえた: romanNumeralFromChord の根音と、和音の音の集まりが 8 つの型(長・短・減・属七・
  短七・半減七・減七・長七)のどれかに一致すればその型、しなければ music21 の三和音の種類で近い三和音にし、harmony.roman_numeral で
  書き直す(短調の vii / VII の扱いなどが music21 と違うため)。それでも決まらない和音(増三和音、音の多い和音)は music21 の書き方のまま
- 終止・句は出さない(music21 には楽譜全体の自動の和声分析・終止の検出はない)

`compare_methods.py` は、手法の TSV の頭の「# 推定しないもの: 調・和声, 終止, 句」の行(method_tsv.py が書く)を見て、
推定しないものを「-」にする(以前は句だけの手法の調が 0% と出ていた)。

### 結果

手順: 実装と設定を DEV だけで決め、コードを固定してから(baseline_methods.py sha1 1a5c45d。固定の後に変えたのは説明の文だけ)TEST を 1 度だけ測った。
TEST は T31・T32 に続いて 3 度目なので参考の数字。TEST を見て設定は変えていない。

| 手法 | DEV 調 / 根音 / RN | DEV 句の頭 正解/予測/一致 | TEST 調 | 根音 | RN | TEST 句の頭 正解/予測/一致 | 適合率 / 再現率 |
|---|---|---|---|---|---|---|---|
| auto(自作) | 93.8 / 93.1 / 86.8% | 4/6/3 | 70.3% | 76.9% | 53.3% | 48/59/24 | 40.7% / 50.0% |
| lbdm | - | 4/7/2 | - | - | - | 48/62/21 | 33.9% / 43.8% |
| music21 | 72.2 / 74.3 / 49.3% | - | 37.2% | 62.4% | 20.1% | - | - |
| music21-simple | 72.2 / 75.7 / 52.8% | - | 37.2% | 62.1% | 19.1% | - | - |

(auto の TEST の根音 76.9% は T35 の volta の扱いの修正の後の値。compare_methods の注釈の読み込みを expert.py に置き換えたとき、
auto と auto-phrase-cadence の数字は bet-snt008-1 の根音 76.5 → 77.3%・正解の終止 16 → 15 だけが変わり、ほかは同じだった。
eval_harmony.py での T35 の変化と同じ)

曲ごと(TEST):

| 曲 | lbdm 句の頭(正解/予測/一致) | auto 句の頭 | music21 調 / 根音 / RN | music21-simple 調 / 根音 / RN |
|---|---|---|---|---|
| moz-snt331-1 | 9/6/3 | 9/5/5 | 100.0 / 60.2 / 51.9% | 100.0 / 68.5 / 57.4% |
| bet-snt008-1 | 16/23/8 | 16/14/3 | 33.3 / 74.9 / 24.3% | 33.3 / 73.5 / 23.1% |
| bet-snt008-3 | 9/14/6 | 9/16/5 | 50.4 / 34.9 / 17.7% | 50.4 / 28.9 / 11.0% |
| chp-mzr013 | 7/10/2 | 7/5/5 | 0.0 / 76.0 / 0.0% | 0.0 / 78.8 / 0.0% |
| chp-mzr019 | 7/9/2 | 7/19/6 | 25.4 / 61.7 / 13.5% | 25.4 / 65.8 / 17.6% |

### 誤りの傾向(TEST を測った後に見たもの)

LBDM:

1. **合計では自作より低い**(F 値 0.38 対 0.45)が、曲によって逆になる。悲愴の第 1 楽章(bet-snt008-1)は自作の 3 に対して 8 一致、
   bet-snt008-3 も 6 対 5。自作の弱い曲(和声の誤りで終止の手がかりが崩れる曲)では、和声を使わない LBDM の方が当たる
2. **句の頭の位置が 1 音ずれる**: 長い音・休みの後の音に境界を置くので、伴奏型の続く所では小節の 2 拍目などに来る
   (bet-snt008-1 の 55・59・63…小節の 2 拍目に 4 小節ごと)。マズルカでは DCML が 3 拍目の弱起に置く句の頭を、次の小節の
   頭の近くに置き、1 拍の許容の外になる(chp-mzr013 の 22:3 対 21:1 など)
3. **最小の間隔 4 小節の副作用**: K.331 では、句の頭(5・13 小節の頭)の直前の弱起の八分音符(4 小節・12 小節の最後の八分)にも
   山があり、1 拍の許容の中だったが、同じ小節の 2 拍目(付点のリズムの後)のより強い山と 4 小節以内なので消えた
   (最小の間隔なしで見ると、どちらも山)。DEV(8 小節の句)に合わせた値で、4 小節の句の曲には粗い。
   また曲の最初の音は間隔の対象にしないので、bet-snt008-3 では 0 小節に 2 つの頭が並ぶ
4. 和声・拍節・繰り返しの手がかりを使わないので、自作のように 4・8 小節の句の長さにそろえる力はない

music21:

1. **調がほぼ曲全体で 1 つになる**(主な原因): music21 10.5.2 の floatingKey の滑らかにする処理は、小節ごとの調の相関の表を
   覚えておく辞書をそのまま書き換えて足していく(`getInterpretationByMeasure` が覚えた辞書を写さずに返し、
   `smoothInterpretationByMeasure` がそれに足す)。このため前の小節の足し算が後の小節に積み重なり、windowSize が 3 以上では
   ほぼ全曲が 1 つの調になる(DEV の 36 小節がすべて A♭ 長調。悲愴の第 1 楽章・ロンドもすべて c、mzr019 はすべて b)。
   DEV で辞書を写してから足すように直して試すと、調 72.2 → 83.3%(window 4)・88.9%(window 8)、RN 52.8 → 61.1%・65.3% に
   上がった(music21-simple。DEV だけで測った。TEST では測っていない)
2. 調がマズルカ op.17-4(chp-mzr013)で 0%: 曲全体を d 短調とした(正解は a 短調と F 長調など)。調が外れるとローマ数字は 0%
3. **根音**: 自作より 14 ポイント低い。bet-snt008-3(2/2 拍子、二分音符ごとにまとめる)では 35% と大きく外れる。
   二分音符の中の音階的な動きが和音に入り、romanNumeralFromChord(3 度の積み重ねで根音を決める)が別の根音を選ぶ。
   「拍の頭と長い音だけ」(music21-simple)は K.331(68.5 対 60.2%)・DEV では効いたが、bet-snt008-3 では逆に下がった(28.9%)
4. 拍ごとに和音を決めるだけで、前後の和音とのつながり(自作の Viterbi)がないので、和音が拍ごとに細かく変わる

### 採用するかの判断の材料

- **調・和声は、music21 をそのまま使う理由はない**: TEST で調 37%・RN 20%(自作は 70%・53%)。floatingKey の不具合を避けて
  直したもの(DEV で調 83〜89%)を試すなら、TEST はすでに 3 度使っているので、PEDB にない DCML の曲で測る必要がある。
  ただし直しても根音(和音の決め方)は自作より低く(DEV で 76% 対 93%)、自作の物差し(下限の目安)としての役目は
  今の数字で足りる
- **句の頭は、LBDM を自作の手がかりの 1 つに足す価値がありうる**: 合計では自作より低いが、和声が崩れる曲で自作より当たる
  (bet-snt008-1 で 8 対 3)。自作の phrase.py の「打鍵の間隔の山」「休み」は LBDM の IOI・休みの列とほぼ同じ情報なので、
  足すなら音高の変化(LBDM の音高の列)と、和声の誤りに強い組み合わせ方(終止の手がかりの重みを和声の確からしさで下げる)を
  試すことになる。その調整・評価は新しい評価のデータ(PEDB にない DCML の曲)で行うのがよい
- 物差しとして残す: `lbdm` と `music21-simple` は、自作の改良の効果を測るときの下限の目安として methods/ に並べておける
  (PEDB の全 61 楽譜で動くことを確かめた。61 楽譜で LBDM は 2 秒、music21 は 80 秒)

## 推奨(選択肢。決めるのはユーザー)

前提: どの深層学習の手法も、このリポジトリの環境(Python 3.12、uv.lock)に入れると依存が大きく変わる(PyG、古い TensorFlow・PyTorch)。
**別の環境(別の venv / conda / Docker / Colab)で全楽譜を 1 度ずつ推定し、結果の TSV だけをこのリポジトリに持ち込む**形を勧める。
この形なら pyproject.toml・uv.lock は変わらず、note_table と画面(T36)は今の TSV の仕組みで使える。外部の手法を
既定の自動分析にするのは、比べた後に決める。

試す順の案:

1. **AnalysisGNN**(最優先の案): 調・ローマ数字・終止・句を 1 度に出し、多声のピアノ曲の句を出す唯一の手法。MIT、今の PyTorch で動く、
   保守されている。公開の RN は 53.0(AugmentedNet のテスト集合)。注意: 「作成中」、学習データ(DLC)に DCML の注釈が入っている
   見込みが高く、TEST の曲が学習に入っていれば数字は甘くなる。
   作業の見積もり: 別の環境づくり(torch + pyg-lib + graphmuse + partitura、mac で pyg-lib が入るか)0.5〜1 日、
   61 曲の推定と CSV からラベルの表への変換 1 日、学習データとの重なりの確認と比較 0.5 日
2. **AugmentedNet**(和声・調の成熟した基準): MIT、Sibelius などで使われている。Full で調 82.9・RN 46.4。終止・句は出さない。
   TensorFlow 2.5 と Python 3.9 以前の固定なので、Mac では Docker か Colab になる見込み。
   見積もり: 環境 0.5〜1 日(Docker / Colab)、変換と比較 1 日
3. **自前で書ける基準**(依存の追加なし): LBDM(句。論文の式から numpy で数十行)と、music21 の floatingKey + 和音の
   romanNumeralFromChord を組み合わせた単純な和声(music21 はすでに任意の依存にある)。どちらも公開の数字は自作より低いか
   ないが、自作の改良の効果を測る物差しになる。見積もり: それぞれ 0.5 日
4. 今は勧めないもの: ChordGNN(アーカイブ済み、Python 3.8 / torch 1.12。後継の AnalysisGNN を試す)、
   RNBert(数字は最も良いが、新しい楽譜に使う手順と重みの公開の記載がなく、ライセンスの記載もない)、
   IDyOM・Melisma・GTTM 系(単旋律向け。数字は民謡・短い旋律のもの。自作の手がかりと重なる)

自作(T31・T32)との使い分けの案: 外部の手法を採るとしても、自作は「依存なしで、どの楽譜でもすぐ動く」既定として残す。
外部の手法の結果(TSV)があればそれを使い、人が直した TSV > 専門家の注釈(T35)> 外部の手法 > 自作、の順にする。
外部の手法の結果は「自動」の一種として扱い、どの手法かを TSV の頭の行で残す。

評価の約束: 外部の手法も、TEST を見て設定を選ばない。外部の手法の学習データに入っていた曲は TEST から外して別に数える。
DCML の TEST はすでに 2 度使った(T31・T32)ので、新しい比較では PEDB にない DCML の曲(MuseScore から MusicXML への変換が要る)も使うのがよい。

## 楽曲分析アプリで見る(T39)

手法ごとの結果は、楽曲分析アプリ(`scripts/score/analysis_app.py`、`make analysis`、`src/score_analysis/app/`)で楽譜ごとに
ページの楽譜に重ねて見られる。依存は music_io と score_analysis と verovio だけ。帯の上で直せる(T41。下の「楽曲分析アプリで直す」)。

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

## 楽曲分析アプリで直す(T41)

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

## 出典

[^own]: このリポジトリの docs/score_analysis_evaluation.md(T31・T32、2026-12-03)
[^augnet]: AugmentedNet の README の表(Table 1・2): https://github.com/napulen/AugmentedNet
[^augreq]: https://raw.githubusercontent.com/napulen/AugmentedNet/main/requirements.txt
[^chordgnn]: Karystinaios & Widmer, "Roman Numeral Analysis with Graph Neural Networks", ISMIR 2023, Table 1: https://arxiv.org/abs/2307.03544
[^chordgnnrepo]: https://github.com/manoskary/chordgnn
[^chordgnnreq]: https://raw.githubusercontent.com/manoskary/chordgnn/main/requirements.txt
[^rnbert]: Sailor, "RNBert: Fine-Tuning a Masked Language Model for Roman Numeral Analysis", ISMIR 2024, Table 4: https://zenodo.org/record/14877455/files/000089.pdf
[^rnbertrepo]: https://github.com/malcolmsailor/rnbert
[^agnn]: Karystinaios ら, "AnalysisGNN: Unified Music Analysis with Graph Neural Networks", Table 2・4: https://arxiv.org/html/2509.06654v1
[^agnnrepo]: https://github.com/manoskary/analysisgnn
[^interactive]: "From Prediction to Collaboration: Interactive Symbolic Music Analysis", ISMIR 2026(要旨に数字なし): https://arxiv.org/abs/2607.13587
[^m21roman]: https://music21.org/music21docs/moduleReference/moduleRoman.html
[^m21key]: https://music21.org/music21docs/moduleReference/moduleAnalysisFloatingKey.html 、https://music21.org/music21docs/moduleReference/moduleAnalysisWindowed.html
[^m21pypi]: https://pypi.org/project/music21/
[^partdoc]: https://partitura.readthedocs.io/en/latest/modules/partitura.musicanalysis.html
[^partpypi]: https://pypi.org/project/partitura/
[^partrepo]: https://github.com/CPJKU/partitura
[^melisma]: https://www.link.cs.cmu.edu/melisma/
[^humkey]: https://www.humdrum.org/Humdrum/commands/key.html
[^humpatt]: https://www.humdrum.org/Humdrum/commands/patt.html
[^humrepo]: https://github.com/humdrum-tools/humdrum-tools
[^cadet]: Karystinaios & Widmer, "Cadence Detection in Symbolic Classical Music using Graph Neural Networks", ISMIR 2022, Table 2: https://arxiv.org/abs/2208.14819
[^pearce]: Pearce, Müllensiefen & Wiggins, "A Comparison of Statistical and Rule-Based Models of Melodic Segmentation", ISMIR 2008, Table 1: https://zenodo.org/records/1417115/files/PearceMW08.pdf
[^idyom]: https://github.com/mtpearce/idyom
[^deepgttm]: 浜中, 「deepGTTM-I: ディープラーニングに基づく局所的グルーピング境界分析器」, JSAI 2016, 表 1: https://www.ai-gakkai.or.jp/jsai2016/webprogram/2016/pdf/131.pdf
[^omnisiamml]: https://github.com/chromamorph/omnisia-recursia-rrt-mml-2019(Meredith, RecurSIA-RRT, https://arxiv.org/abs/1906.12286 で使われた版)
[^omnisia]: https://github.com/chromamorph/omnisia
[^algomus]: https://gitlab.com/algomus.fr/algomus-data(README)
[^lbdm]: Cambouropoulos, "The Local Boundary Detection Model (LBDM) and its Application in the Study of Expressive Timing",
  Proceedings of ICMC 2001。式と重み・Simple Picker は Pearce ら 2008(上の [^pearce])の 2.2 節・3.2 節の記述から写した
  (Cambouropoulos の原論文は読んでいない)
