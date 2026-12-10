# IDyOM の導入と、コラール集 BCMCL の解析(T47・T48・T49)

IDyOM(Information Dynamics of Music。Pearce の予期の統計モデル)をリポジトリの外に入れ、バッハのコラール集 BCMCL で
単旋律・和声・和音名の取り込みと解析が通ることを確かめた記録(1〜5 節、T47、2026-12-04)、楽譜にも演奏にも使う入出力と
コラールの流れ(6 節、T48)、交差検証による設定の選択と曲集の解析(7・8 節、T49)。方針は工程表(docs/development/plan.md)の「IDyOM の導入」。

## 1. 入れたもの

| もの | 版 | 場所 | 入れ方 |
|---|---|---|---|
| SBCL | 2.6.11(arm64) | /opt/homebrew/bin/sbcl | `brew install sbcl` |
| Quicklisp | quicklisp.lisp(SHA-256 4a7a5c2a…c2b17)、dist `quicklisp 2026-11-29` | `/Users/jun/git/8-Claude/idyom-env/quicklisp/` | 下のコマンド(~/quicklisp は使わない) |
| IDyOM | 1.8(2026-09-28 のリリース、GPL-3) | `/Users/jun/git/8-Claude/idyom-env/quicklisp/local-projects/idyom-1.8/` | リリースの `idyom-1.8.zip`(SHA-256 48c50991…5cee)を展開して置く |
| 依存(Quicklisp が取る) | clsql 20221106、cl-ppcre、midi 20070618、closer-mop、psgraph、cl-csv、fiveam など | 同じ `quicklisp/dists/` | `ql:quickload "idyom"` の初回に自動で |
| SQLite | macOS に入っているもの | (システム) | **何もしなくてよかった**(CLSQL が libsqlite3 をそのまま見つけた) |
| コンパイル済みのファイル | — | `/Users/jun/git/8-Claude/idyom-env/fasl-cache/` | init.lisp が ASDF の出力先をここに向ける(~/.cache/common-lisp を使わない) |

合わせて 56MB。リポジトリには IDyOM 本体も Quicklisp も入れない(GPL のコードを混ぜない。工程表の方針)。

```sh
brew install sbcl
mkdir -p /Users/jun/git/8-Claude/idyom-env/dl && cd /Users/jun/git/8-Claude/idyom-env/dl
curl -sSLO https://beta.quicklisp.org/quicklisp.lisp
sbcl --non-interactive --no-userinit --load quicklisp.lisp \
  --eval '(quicklisp-quickstart:install :path "/Users/jun/git/8-Claude/idyom-env/quicklisp/")'
curl -sSLO https://github.com/mtpearce/idyom/releases/download/v1.8/idyom-1.8.zip
unzip -q idyom-1.8.zip && mv idyom-1.8 ../quicklisp/local-projects/
```

初回の読み込み(依存の取得とコンパイル)は 20 秒ほど。2 回目からの起動(SBCL + IDyOM の読み込み + データベースへの接続)は約 0.6 秒。

- **~/.sbclrc などホームの設定は書き換えていない。** IDyOM の wiki の手順は ~/.sbclrc に読み込みを書くが、代わりに
  `scripts/score/idyom/init.lisp` を `--no-userinit` で読む
- libsqlite3 が見つからない環境では `brew install sqlite` し、環境変数 `IDYOM_SQLITE_LIB=/opt/homebrew/opt/sqlite/lib/libsqlite3.dylib`
  を付けて動かす(init.lisp が `clsql:push-library-path` でそのフォルダを足す。このマシンでは不要だったので未確認)
- SBCL の既定のヒープ(1GB)では和声(h-cpitch)の解析が `Heap exhausted` で止まる。`run.sh` は `--dynamic-space-size 8192`(8GB。
  `IDYOM_HEAP_MB` で変える)で起動する

## 2. 動かし方

Lisp のスクリプトは `scripts/score/idyom/`。どれも `run.sh` から動かす
(中身は `sbcl --dynamic-space-size 8192 --noinform --non-interactive --no-userinit --load init.lisp --load <スクリプト> --end-toplevel-options <引数>`)。
引数は `key=value`(値は Lisp の読み方。記号はキーワードになる。例 `source=(cpitch (cpint cpintfref))`)。

| スクリプト | すること |
|---|---|
| `init.lisp` | Quicklisp・IDyOM を読み込み、*idyom-root*(作業のフォルダ)とデータベースの場所を環境変数から決める。引数の読み取りの関数 |
| `init-db.lisp` | データベースの表を作り直す(中身はすべて消える)。作業のフォルダの学習済みモデル・分割のキャッシュも消す |
| `import.lisp` | 曲を取り込む。`type=krn\|mid\|lisp path=<フォルダ/ か ファイル> id=<番号> description=<説明> [spines=all]` |
| `analyse.lisp` | 解析して出来事ごとの表(.dat)を書く。`id= target=(cpitch) source=(cpitch) models=stm\|ltm\|ltm+\|both\|both+ k=10 texture=melody\|harmony out=<フォルダ> [voices= pretraining= fold-cache= ltm-cache=]` |
| `events.lisp` | 取り込んだ曲の出来事の数、または 1 曲の出来事ごとの観点の値を出す(取り込みの確かめ用) |
| `run.sh` | 上を ~/.sbclrc なしで動かす |

環境変数:

| 名前 | 意味 | 既定 |
|---|---|---|
| `IDYOM_ENV` | Quicklisp と IDyOM を入れたフォルダ | `/Users/jun/git/8-Claude/idyom-env` |
| `IDYOM_DB` | データベース(SQLite)のファイル | `output/idyom/idyom.sqlite`(今いるフォルダから) |
| `IDYOM_ROOT` | IDyOM の作業のフォルダ(`data/cache`・`data/models`・`data/resampling`) | `IDYOM_DB` と同じフォルダ |
| `IDYOM_HEAP_MB` | SBCL のヒープ(MB) | 8192 |
| `IDYOM_SQLITE_LIB` | libsqlite3 の場所(要るときだけ) | なし |

例(リポジトリの直下で。データベースと作業のフォルダは output/idyom/。T47 の検証は scratchpad の T47/ に置いた):

```sh
scripts/score/idyom/run.sh init-db
scripts/score/idyom/run.sh import type=krn path=/path/to/krn/sop/ id=1 "description=BCMCL soprano"
scripts/score/idyom/run.sh analyse id=1 "target=(cpitch)" "source=(cpitch)" models=both+ k=10 out=output/idyom/out/
scripts/score/idyom/run.sh import type=krn path=/path/to/krn/satb/ id=3 "description=BCMCL SATB" spines=all
scripts/score/idyom/run.sh analyse id=3 "target=(h-cpitch)" "source=(h-cpitch)" models=stm texture=harmony out=output/idyom/out/
```

注意:
- **学習済みモデルのキャッシュはデータセットの番号で引かれる**(`data/models/cpitch_NIL_1-3:10_melody.ppm` など。中身は見ない)。
  同じ番号で別の曲を取り込み直すと古いモデルを使ってしまうので、analyse.lisp は既定でキャッシュを使わない(`ltm-cache=nil`)。
  init-db.lisp はキャッシュも消す
- **交差検証の分け方**は `data/resampling/<番号>-<k>.resample.gz`(gzip した S 式 `(((TEST (0 7 …)) (TRAIN (1 2 …))) …)`、曲の番号は 0 から)。
  初回に作って残し、以後は使い回す。分け方は乱数だが、SBCL の乱数の種は起動ごとに同じなので、キャッシュを消しても同じ分け方になった。
  **このファイルを自分で書けば、決めた組分け(a/b の版や同じ旋律の曲を同じ組にする。T49)で交差検証できる**。T47 では、比べるために
  データセット 1 の分け方を他のデータセットの番号にも写した
- idyom:idyom は最後に予測を表(dataframe)に直して平均を出す。和声では予測の分布が数千の列になり、そこが計算の本体より長い
  (h-cpitch の STM で予測 16 秒・.dat を書く 5 分・表への変換 5 分。全体 629 秒)。analyse.lisp は中の 2 段(`resampling:idyom-resample` と
  `resampling:format-information-content`)を呼び、平均は書いた .dat から求める。観点の自動選択(`source=select`)はまだ通していない(T49)

## 3. 確かめたこと

### 3.1 データ

BCMCL v1.0 の `Algorithm_D/` の 123 ファイル(120 曲。10.07a/b など 3 曲は 2 版)。MusicXML を使い捨ての変換
(scratchpad の `T47/convert.py`。`music_io.musicxml.read` で読む)で kern・MIDI・IDyOM の :lisp の形にした。

- パート P1(ソプラノ)・P4(バス)を単旋律に、P1〜P4 を 4 声に。重音はなかった(あれば最高音)。タイは `music_io.musicxml.read` がつなぐ
- 拍子 4/4 109 曲・3/4 13 曲・2/2 1 曲。弱起 81 曲。ソプラノ 6,289 音・バス 7,201 音・4 声 27,263 音、ソプラノのフェルマータ 717、ソプラノの休符 30
- 調号はあるが、MusicXML に `<mode>` がない。変換では「終わりの(なければ初めの)バスの音が長調の主音か短調の主音か」で長調 0・短調 9 を仮に決めた
  (長調 81・短調 42)。cpintfref(調の主音からの音程)などは調号と mode から求まるので、T48 で調の決め方を決める
- **BWV 185.06 の P1 は弱起が他のパートより長い**(付点 4 分 + 8 分、音域が A5〜D6)。ソプラノではなく器楽の上声部の可能性がある。
  パートの並びの検査(T48)で確かめる

### 3.2 単旋律(cpitch)

123 曲すべてを取り込み、cpitch を cpitch だけで予測した(10 分割の交差検証。分け方は 3 つの形で同じもの)。
平均は「曲ごとの平均 IC の平均」(IDyOM の要約と同じ)。かっこ内は出来事の平均。

| 流れ | 入力 | 出来事(行) | STM | LTM | BOTH+ |
|---|---|---|---|---|---|
| ソプラノ | kern | 6,289 | 3.208(3.176) | 2.419(2.466) | **2.275**(2.299) |
| ソプラノ | MIDI | 6,289 | 3.208 | 2.419 | 2.275 |
| ソプラノ | :lisp | 6,289 | 3.208 | 2.419 | 2.275 |
| バス | kern | 7,201 | 4.112 | 2.844 | 2.822 |
| バス | :lisp | 7,201 | 4.112 | 2.844 | 2.822 |

- **1 音 1 行**: 出力の行の数は取り込んだ音の数と同じ(ソプラノ 6,289 行・123 曲。タイでつないだ音は 1 行)。3 つの入力の形で cpitch の IC は一致した
- 既知の値との比較: Pearce(2005)の Dataset 2(バッハのコラールの旋律 185 曲、10 分割)は cpitch だけで STM 3.139・LTM 2.444・
  LTM+ と STM の組み合わせ 2.342 bit(表 6.6)、観点を選んだ系で 1.953 bit(7.5.2 節)。ここでは STM 3.208・LTM 2.419・BOTH+ 2.275、
  観点を手で足した `source=(cpitch cpint cpintfref (cpint cpintfref))` で **1.923 bit**、`(cpint cpintfref (cpint cpintfref))` で 1.917 bit。
  **文献の目安(2 bit 前後)に近い**。曲集が違い(BCMCL には同じ旋律の別の和声づけや a/b の版があり、LTM が有利になりうる)、
  観点も選んでいないので目安としての比較(設定の選択は T49。同じ旋律の曲は同じ組に入れる)
- 同じ入力で 2 度動かすと、.dat はバイト単位で同じだった(STM・BOTH+)。分け方のキャッシュを使わない設定でも、新しい SBCL の起動ごとに同じ分け方になり、同じ結果
- 繰り返しの多い短い列(8 音の型を 8 回、64 音)の STM: 繰り返しごとの平均 IC は 2.66・1.57・0.83・0.60・0.48・0.41・0.35・0.31 bit、
  エントロピーは 2.25 から 1.08 へ。**繰り返すほど下がる**

### 3.3 出力の列

`.dat` は空白区切り、1 行目が列名、1 行 1 出来事。ファイル名は IDyOM が設定から付ける
(例 `1-cpitch-cpitch-nil-nil-melody-nil-10-both+-nil-t-nil-c-nil-t-t-x-3.dat`)。単旋律(cpitch)の 65 列:

- 出来事の情報: `dataset.id` `melody.id`(曲の番号、1 から、取り込んだ順)`note.id`(曲の中の出来事の番号、1 から、発音の順)`melody.name`(曲の説明。
  kern・MIDI はファイル名、:lisp は書いた名前。引用符つき)と、取り込んだ属性 `vertint12 articulation comma voice ornament dyn phrase bioi deltast
  accidental mpitch cpitch barlength pulses tempo mode keysig dur onset`(なければ `NA`)
- 予測する観点ごとに: `cpitch.order.ltm.cpitch` `cpitch.order.stm.cpitch`(使った文脈の長さ)、`cpitch.weight.ltm` `cpitch.weight.stm`
  `cpitch.weight.ltm.cpitch` `cpitch.weight.stm.cpitch`(組み合わせの重み)、`cpitch.probability` `cpitch.ic` `cpitch.entropy`、
  予測の分布 `cpitch.60` 〜 `cpitch.88`(アルファベットの要素ごとの確率。ソプラノは 29 列)
- 全体: `probability` `ic` `entropy` `information.gain`(予測の前後の分布の KL。曲の最初の出来事は NA)
- **IC の列名は `ic`(全体)と `<観点>.ic`**(`information.content` ではない)。予測する観点が 1 つなら両者は同じ値
- 和声(h-cpitch)では観点の列が `h-cpitch.order.stm.h-cpitch` など、分布の列が `h-cpitch.28_56_59_64`(音高を `_` でつないだもの)の形で、
  BCMCL の 4 声では 3,441 列(列の合計 3,458)、h-cpitch の STM の .dat は 411MB

### 3.4 入力の形(kern・MIDI・:lisp)と、タイ・休符・弱起・フェルマータ

IDyOM が取り込めるのは kern(`:krn`)・MIDI(`:mid`)・テキスト(`:text`。1 行 1 曲の音高の列。長さは一定)と、
**`:lisp`(IDyOM のデータベースの形そのものの S 式)**。:lisp は `("説明" 時間の単位 中央の C ("曲の名前" 出来事 …) …)` で、
出来事は `((:onset 0) (:dur 24) (:deltast 0) (:bioi 0) (:cpitch 74) (:keysig -2) (:mode 9) (:barlength 96) (:pulses 4) (:phrase 1) (:voice 1) …)`
(全音符 = 96)。データベースの表の列は決まっている(onset・deltast・bioi・cpitch・mpitch・accidental・dur・keysig・mode・barlength・pulses・
phrase・dyn・tempo・ornament・comma・articulation・vertint12・voice)。

| | kern | MIDI | :lisp(自分で書く) |
|---|---|---|---|
| タイ | `[` `_` `]` を 1 音につなぐ(長さを足す)。確かめた | 1 つの音として書けばよい | 1 つの出来事として書く |
| 休符 | 出来事にならない。次の音の `deltast`(前の音の終わりからの間)と `bioi` に入る。確かめた | 同じ(音のない時間) | 同じ(自分で deltast を入れる) |
| 弱起 | 最初の `=1` の小節線で、弱起の音の onset を「1 小節目の頭 = 小節の長さ」になるようずらす。最初の音の `bioi` と `deltast` がずらした量になる(MIDI・:lisp は 0) | 時刻のまま。小節の位置(posinbar)を合わせるには、こちらで弱起の前に空白を置く | onset を自分で決める(T47 では弱起の前に空白) |
| フェルマータ | `;` の音を句の終わり(phrase −1)、次の音を句の頭(+1)。最初の音も +1 | 読まない(phrase はすべて 0) | 自分で書く(T47 の変換は −1 だけ) |
| 調・拍子 | `*k[…]` と `*g:` などの調、`*M4/4`。mode は調のトークンの大文字・小文字 | 調号・拍子のメタイベント(mode は長短の印から 0/9) | 自分で書く |
| 声部 | スパイン。**既定では 1 本目のスパインしか取り込まない**(`kern2db::*spines*` が `(1)`)。和声には `spines=all` | トラックごとに声部 1, 2, …(音のないトラックは数えない) | `:voice` |
| 書く手間 | 音価を kern の記号に分ける(付点・連符)、スパインの時刻をそろえる | 簡単(形式 1、トラックごと) | 最も簡単。属性をすべて自分で決められる |

- cpitch の IC は 3 つの形で一致した。違うのは phrase(kern だけ)・最初の音の bioi・deltast(kern の弱起の扱い)
- 4 声の切り口の数は MIDI・:lisp が 9,355、kern が 9,360。違いは BWV 185.06 だけで、P1 の弱起が他より長いため、kern の弱起の補正が
  スパインごとに違う量になった(3.1 の注)

### 3.5 和声(4 声の切り口、`:texture :harmony`)

- 取り込み: 4 声を 1 曲にまとめて取り込む(kern は 4 スパインで `spines=all`、MIDI は 4 トラック、:lisp は `:voice` 1〜4)。どれも通った
- 切り口の作り方(IDyOM の `composition->harmony`。Conklin 2002 の full expansion): **新しい音が鳴る時刻ごとに、そのとき鳴っている音
  (前から伸びている音・タイでつないだ音を含む)をすべて集めて 1 つの出来事**にする。切り口の長さは次の切り口までに切り詰める。
  どの声部も鳴っていない時刻(全休符)は切り口にならない。`voices=(1 4)` などで声部を選べる。同じ音高の重複は残る(例 `(55 55 62 71)`)
- BCMCL の 4 声: 9,355 の切り口(4 音 9,241・3 音 70・2 音 39・1 音 5)、h-cpitch の種類 3,441(音高クラスの集合では 383)
- 和声の観点: 基本の観点は `h-cpitch`(切り口の音高の並び)。導出の観点は `h-cpitch-class` `pc-set` `pc-set-type` `pc-chord` `bass-pc` `bass-int`
  `root-pc` `root-int` `sd-chord` `gct` `gct-root` `parn88-root` など。`events.lisp` で、`(50 57 62 66)` -> pc-set `(2 6 9)`・root-pc 2 のように求まることを確かめた
- 解析(`target=(h-cpitch)`):

| データ | 入力 | 学習 | source | 切り口(行) | 平均の IC(bit) | エントロピー | 予測の時間 | 全体の時間 |
|---|---|---|---|---|---|---|---|---|
| 全 123 曲 | kern | STM | (h-cpitch) | 9,360 | 11.575 | 8.643 | 16 秒 | 323 秒 |
| 全 123 曲 | MIDI | STM | (h-cpitch) | 9,355 | 11.574 | 8.642 | 15 秒 | 311 秒 |
| 全 123 曲 | kern | BOTH+(10 分割) | (h-cpitch) | 9,360 | 10.580 | 9.831 | 458 秒 | 753 秒 |
| 全 123 曲 | kern | BOTH+ | (root-pc pc-set)(wiki の例) | — | — | — | 30 分で終わらず止めた | — |
| 最初の 10 曲 | :lisp | BOTH+(10 分割) | (h-cpitch) | 753 | 8.782 | 7.831 | 1.8 秒 | 2.7 秒 |
| 最初の 10 曲 | :lisp | BOTH+ | (root-pc pc-set) | 753 | 8.099 | 8.256 | 112 秒 | 113 秒 |
| 最初の 10 曲 | :lisp | BOTH+ | (pc-chord) | 753 | 8.692 | 7.821 | 111 秒 | 112 秒 |

- **h-cpitch そのものの予測は IC が大きい**(4 声の音高の組をそのまま当てるので、アルファベットは 3,441。log2 3441 = 11.7 bit)。
  STM はほぼ一様に近い。BOTH+ でも 10.6 bit。和声の「驚き」を見るには、和音の種類(pc-set・root-pc・gct など)を当てる形にする必要がある(T49)
- **導出の観点を source にすると遅い**: 10 曲で h-cpitch だけの 60 倍(導出の観点の予測を h-cpitch のアルファベット全体に写すため)。
  全曲(切り口 12 倍・アルファベット約 6 倍)では数時間かかる見込みで、30 分で止めた。T49 では、導出の観点を予測の対象にする道
  (IDyOM が導出の観点を target にできるか)と、和音を音高クラスの集合などに縮めてから :lisp で渡す道を確かめる
- **出力を書く時間が長い**: h-cpitch の STM では予測が 16 秒で、.dat(予測の分布 3,441 列 × 9,360 行、411MB)を書くのに約 5 分。
  T48 では、要る列だけを書く(予測の集合から IC・エントロピー・確率を取り出す)出力を Lisp の側に作るのがよい
- メモリ: 最大 3.3GB(SBCL のヒープ 8GB)

### 3.6 和音名(BCMCL の Algorithm D)を出来事の列として渡す

- データベースの出来事の列は決まっていて、文字の和音名を入れる列はない。IDyOM の観点も音高と時間から計算するものだけ
- **代案(確かめた)**: 和音名を整数に置き換えて `cpitch` の列に入れ、:lisp で取り込み、cpitch を cpitch だけで予測する。
  BCMCL の和音名は 6,591 個・108 種類(最後のパートの歌詞の 5 行目にある切り口だけ。和音名のない切り口は飛ばした。
  `Algorithm_D_all_chords.txt` は和音名のない切り口に前の和音名を入れ、候補を 2 つ持つ切り口もある。T48 でどちらを使うか決める)。結果(10 分割): STM 5.091・LTM 4.023・
  BOTH+ 4.186 bit。分布の列は `cpitch.1` 〜 `cpitch.108`(整数と和音名の対応は変換の側で持つ)。cpint・cpintfref などの導出の観点は
  意味を持たないので使えない(cpitch だけ)
- そのほかの道(未確認): (a) 和音名を音高の集合(根音位置の三和音など)にして :harmony の切り口として渡し、`root-pc`・`pc-set` などで予測する。
  (b) IDyOM に新しい観点を足す(Lisp の改変になり GPL の扱いが要るので避ける)。T49 では (a) と整数の符号化を比べる

### 3.7 Pearce(2005)の曲集での確かめ(2026-12-09)

Pearce(2005)の Dataset 2(バッハの 4 声コラール BWV 253〜438 のソプラノ、185 曲・平均 49.876 音・音高 21 種。Pearce & Wiggins 2004 が
Humdrum の kern から選んだ比較用の曲集)に近い曲集を作り、同じ設定で測った。

- データ: harmonic_analysis の中の `bach-371-chorales-master-kern/kern/`(Riemenschneider の 371 曲の kern。CCARH。リポジトリに入れない)から、
  `!!!SCT` の BWV が 253〜438 のものを選んだ。188 ファイル・184 の BWV(267・325・335・339 は 2 つのファイルにあり、番号の小さいファイルを使った。
  279・416 は BWV の番号が付いたファイルがない)。kern の 4 本目のスパイン(`*Isoprn`。すべての曲で 1 本目がバス、4 本目がソプラノ)を
  `import type=krn spines=(4)` でそのまま取り込んだ(IDyOM の kern の読み込みがタイをつなぎ、休符を除く)
- 取り込み: **184 曲・9,159 音(平均 49.78 音)・音高 22 種(MIDI 57〜81)**。Pearce の 185 曲・平均 49.876 音・21 種とほぼ同じ
- 設定: target・source とも cpitch、10 分割の交差検証(IDyOM の既定の分け方)、それ以外は IDyOM 1.8 の既定。値は曲ごとの平均 IC の平均(かっこは出来事の平均)

| モデル | ここ(bit) | Pearce(2005)の表 6.6(bit) | 差 |
|---|---|---|---|
| STM | **3.138**(3.058) | 3.139 | −0.001 |
| LTM | **2.440**(2.431) | 2.444 | −0.004 |
| LTM+ | 2.377(2.349) | — | |
| BOTH(LTM + STM) | 2.402(2.370) | — | |
| BOTH+(LTM+ + STM) | **2.371**(2.331) | 2.342 | +0.029 |

- **STM は 0.001 bit、LTM は 0.004 bit の差で一致した**。STM は曲の中だけで学ぶので分け方に左右されず、データと読み込みがほぼ同じことを示す。
  LTM の小さな差は、曲が 1 つ少ないことと分け方の違いで説明できる程度
- BOTH+ は 0.03 bit 高い。Pearce の LTM と STM の組み合わせ方(重みの付け方のバイアスなど)が、IDyOM 1.8 の既定と同じかは確かめていない
  (出来事の平均では 2.331 で、こちらの方が近い。Pearce の表がどちらの平均かも確かめていない)
- 観点を手で足した系(観点の選択はしていない): `source=(cpitch cpint cpintfref (cpint cpintfref))` で LTM 2.189・BOTH+ 2.170、
  `(cpint cpintfref (cpint cpintfref))` で LTM 2.233・BOTH+ 2.212 bit。Pearce が観点を選んだ系の 1.953 bit(7.5.2 節)には届かない。
  Pearce の系は音価・拍などと組み合わせた観点を含むので、同じ値にするには観点の自動選択(T49)が要る。
  なお BCMCL で同じ手の系が 1.92 bit と低かったのは、BCMCL に同じ旋律の別の和声づけや a/b の版が入っていて、LTM が有利になるためと考えられる(T49 で同じ旋律を同じ組に入れて測り直す)
- 調号と長短: kern の `*k[...]` と `*G:` などから keysig・mode が入る(短調の曲で mode 9 を確かめた)
- 同じ設定で 2 度動かすと .dat は同じだった。時間は 1 つのモデルにつき 1〜2 秒(手の観点の系で 5〜7 秒)
- 結論: **オリジナルの IDyOM 1.8 は、Pearce(2005)の cpitch の STM・LTM の値をほぼそのまま再現する**。取り込み・設定・平均の取り方の確かめとして十分で、
  この環境を T48 以降の基準(Python に書き換えるなら比べる相手、T51)にできる
- 作業のファイル(使い捨て): scratchpad の `pearce/`(選んだファイルの一覧 files.txt、データベース、出力)

## 4. かかる時間(Apple Silicon の Mac、1 回の起動ごと)

| 処理 | 時間 |
|---|---|
| SBCL の起動 + IDyOM の読み込み + 接続 | 約 0.6 秒(初回のコンパイルは約 20 秒) |
| 取り込み(BCMCL 全曲) | ソプラノ・バス 0.3 秒、4 声 1.0 秒、和音名 0.3 秒 |
| 単旋律 cpitch、全 123 曲の 10 分割の交差検証(学習 + 予測) | STM 0.4 秒・LTM 1.3 秒・BOTH+ 1.5 秒(起動を含めて 2 秒) |
| 単旋律、観点 4 つ(cpitch cpint cpintfref と連結)の BOTH+ 10 分割 | 約 7 秒 |
| 1 曲の解析(BCMCL のソプラノ全体で LTM を学習して BOTH+) | 起動を含めて 1.4 秒(cpitch)・1.7 秒(観点 4 つ) |
| 和音名(cpitch に符号化)の 10 分割 | 3〜5 秒 |
| 和声 h-cpitch、全 123 曲(9,360 切り口) | STM 予測 16 秒(.dat を書くのに +5 分)、BOTH+ 10 分割 予測 7.6 分(+5 分) |
| 和声、source に導出の観点(root-pc pc-set) | 10 曲で 112 秒。全曲は 30 分で終わらず |

T51(Python への書き換えの判断)への材料: 単旋律は 1 回の起動ごとに数秒で、交差検証や演奏(T52)で何度も動かすにも遅くない。
入れる手間も小さかった(Homebrew の SBCL と Quicklisp だけ。ホームの設定に触らずに動く)。遅いのは和声の h-cpitch(アルファベットが数千)で、
観点・学習の方式・アルファベットの縮め方(pc-set など)を T49 で選ぶときに時間を見て決める。足りない観点(連続値のベロシティなど)は T52 で確かめる。

## 5. T48 への申し送り

- **入力の形は :lisp を勧める**。Python から S 式を書くだけで、kern の音価の記号(付点・連符)やスパインの時刻合わせ、MIDI のメタイベントが要らない。
  onset・dur・cpitch・keysig・mode・barlength・pulses・phrase・voice を自分で決められ、弱起・フェルマータ・調も渡せる。
  依存も増えない。kern・MIDI でも cpitch の結果は同じ。MIDI は phrase を渡せない
- 時間の単位は全音符 = 96(:lisp の頭で変えられる。3 連符には 96 で足りる。32 分音符の 3 連符が要れば 192 など)
- **対応表**: IDyOM の出力の `melody.id` は取り込んだ曲の順(1 から)、`note.id` は曲の中の発音の順(1 から)。単旋律ではこちらで書いた出来事の順
  (onset の順。同じ onset の音は書かない)と一致するので、「(曲, 出来事の番号) -> 音符 ID」の表を変換の側で持てばよい。
  和声では切り口の番号 -> その時刻に鳴っている音符 ID の集合(新しく鳴った音と伸びている音を分けて持つ)
- 和声の入力: 4 声を `:voice` 1〜4 で 1 曲に。切り口は IDyOM が作る(伸びている音を含む)。新しい音の時刻ごとなので、経過音でも切り口が増える。
  和音名の列は整数を cpitch に入れて別のデータセットにする(3.6)
- 調(mode): BCMCL の MusicXML に mode がないので決め方が要る(BCMCL の和音名の最後の和音、自作の調の推定など)
- パートの並びの検査: BWV 185.06 の P1(3.1)
- 交差検証の組分けは `data/resampling/<番号>-10.resample.gz` を書いて与えられる(2 節)。学習済みモデルのキャッシュは番号で引かれるので使わないか、取り込み直したら消す
- 出力の .dat は和声で大きい(数百 MB)。読むときは要る列(`melody.id` `note.id` `ic` `entropy` `probability` と観点ごとの ic・entropy)だけを取る。
  `format-information-content` の詳細度 2(曲ごとの平均だけ)も使える

## 6. 入出力と流れ(T48、2026-12-10)

### 6.1 作ったもの

| もの | すること |
|---|---|
| `src/music_io/idyom.py`(楽譜にも演奏にも使う) | 出来事(`Event`: 時刻・音価・音高(整数)・元の音符 ID の組・声部・句の印・名前)と列(`Sequence`: 1 曲の出来事・調号・長短・小節の長さ)。`to_lisp`(:lisp の入力。時刻が 96 で割り切れなければ単位を細かくする)、`melody_table`・`harmony_table`(対応表: 曲の番号・出来事の番号 -> 出来事か切り口)、`harmony_slices`(IDyOM の :texture :harmony と同じ切り口)、`write_resampling`(交差検証の分け方のファイル)、`read_output`(.dat と compact の表)、`attach`(出力を対応表に付ける。行の食い違いは止まる)、`write_result`・`read_result`(結果の TSV)、`Idyom`(run.sh を動かす。IDyOM がなければ `IdyomUnavailable` で場所の直し方を出す) |
| `src/score_analysis/idyom.py` | BCMCL の 1 曲から流れ(melody・bass・harmony・chord_a〜chord_d)を作る(`chorale`)。声のパートの選び方、長短の仮の決め方、句の印(フェルマータ)、和音をまとめた段の切り口の照合、和音名の符号、コラールの組分け(`make_groups`)と組を守る分割(`group_folds`) |
| `src/music_io/musicxml.py` に足したもの | `part_names`(パートの名前)、`note_elements`(タイで続く音を含むすべての note 要素と歌詞。read と同じ音符 ID・時刻)、`read_lyrics` |
| `scripts/score/idyom/analyse.lisp` に足したもの | `format=compact`: 予測する観点が 1 つのとき、出来事ごとの probability・ic・entropy だけを書く(予測の分布から自分で求める。IDyOM の表への変換を通さないので和声でも速い) |
| `scripts/score/idyom/select.lisp`(T49) | 観点の自動選択(IDyOM 1.8 の `viewpoint-selection:dataset-viewpoint-selection`) |
| `scripts/score/idyom_analyze.py` | prepare(流れ・取り込み・分け方)・run(交差検証)・select・write(結果のファイル)・summary(見通し) |
| `tests/test_idyom.py` | 小さな 4 声の楽譜(タイ・前打音・フェルマータ・和音名)で列・対応表・切り口・出力の読み取り・結果のファイル・組分け。IDyOM があれば取り込みから出力まで(単旋律の組を決めた分割と、和声の切り口の数) |

### 6.2 流れの作り方(コラール)

- **声のパート**: BCMCL のパートの並びは曲で違う。123 曲のうち 107 曲は P1〜P4 が S・A・T・B だが、16 曲(BWV 112.05・128.05・136.06・137.05・172.06・185.06・19.07・194.06・250・251・252・29.08・31.09・78.07・91.06・97.09)は
  器楽(ホルン・オーボエ・トランペット・ティンパニ・フルート・ヴァイオリン)のパートが前にある。そこで**名前が Voice のパート(最後のパートを除く)を上から S・A・T・B** とした(すべての曲でちょうど 4 つ)。
  **T47 は P1・P4 を使っていたので、この 16 曲ではソプラノ・バスの代わりに器楽のパートを解析していた**(3.1 の BWV 185.06 の P1 はヴァイオリン)。数字は 7 節で測り直した
- 旋律 = ソプラノ(重音は最高音)、バス = バスの声部(重音は最低音)、和声 = 4 声(:voice 1〜4)。タイはつなぎ(`musicxml.read`)、装飾の音(前打音・後打音)は除いて数える(BCMCL には 0)。重音も 0
- 時刻は四分音符を 1 とする Fraction。**弱起**は、1 小節目の頭が小節の長さの倍数になるよう前に空白を置く(81 曲。posinbar・fib などが拍に合う)。結果のファイルでは空白を引いて楽譜の頭を 0 に戻す
- **長短**(BCMCL の MusicXML に mode がない): 1) 終わりのバスの音が調号の長調・短調の主音のどちらか(104 曲)、2) 初めのバスの音(3 曲)、3) バスでの長さの合計が長い方(16 曲。終わりがフリギアの半終止や教会旋法の曲)。
  短調 59・長調 64。T47 は 3) がなく 16 曲を長調にしていた。cpintfref(調の主音からの音程)などに効く。人は確かめていない
- **句の印**: ソプラノのフェルマータの音を句の終わり(−1)、その次の音と最初の音を句の頭(+1)。kern の IDyOM の取り込みと同じ。フェルマータは 726
- 和音名の流れ: 和音をまとめた段(最後のパート)の歌詞の 5 番(和音名の 1 つ目の候補。2 つ目の候補は 6・7 番にあるが使わない)。和音名のない切り口は飛ばす。
  和音名を整数(名前の順に 1 から)にして cpitch に入れる(3.6)。切り口の音高クラスの集合を整数にした harmony_pcset も作った(7 節)

### 6.3 BCMCL の全曲で作った列(完了条件)

| 流れ | 出来事 | 曲ごと | 種類 | 注 |
|---|---|---|---|---|
| melody(ソプラノ) | 6,215 | 32〜109 | — | T47 の 6,289 は 16 曲で器楽のパート |
| bass | 7,411 | 30〜144 | — | T47 は 7,201 |
| harmony(4 声の切り口) | 9,445 の切り口(4 声の音 27,698) | 38〜172 | — | IDyOM の切り口の数と同じ(7 節の解析の行の数で確かめた) |
| harmony_pcset | 9,445 | 38〜172 | 373 | 切り口の音高クラスの集合 |
| chord_a / chord_b / chord_c / chord_d | 4,515 / 6,624 / 6,591 / 6,591 | 14〜83 / 32〜122 / 32〜122 / 32〜122 | 109 / 109 / 108 / 108 | A は数字付き低音のある切り口だけ |

- 除いた音: 装飾の音 0、重音で落とした音 0(BCMCL にない)。曲は 123 すべてで作れた(取り込みでも 123 曲)
- **C と D の 1 つ目の和音名はすべての切り口で同じ**(D は 2 つ目の候補(歌詞の 6・7 番、471 の切り口)を足すだけ)。したがって chord_c と chord_d の結果は同じになる
- **和音をまとめた段の切り口と、4 声から作った切り口**: 時刻と音高クラスの集合が一致するのは 92 曲。合わない 31 曲は、和音をまとめた段が
  **器楽・通奏低音を含むすべてのパートの切り口**だから(すべてのパートから作ると 123 曲すべてで一致)。通奏低音が八分音符で動く所(経過音)や、器楽の上声部の音が足される。
  したがって BCMCL の和音名(A〜D)は全パートの切り口に付いていて、4 声の切り口(harmony)とは数が違う(切り口 9,617 と 9,445)
- 組分け: a/b の版と、ソプラノの音程の列(同じ音の繰り返しを除く)の difflib の比が 0.7 以上の曲を同じ組に(T53 と同じ規則)。**65 組、うち 2 曲以上の組が 32(90 曲)**、最大 7 曲。
  組を守る 10 分割は 13・13・13・12×7 曲。T53 は music21 の最初のパートをソプラノとしていたので、器楽のパートのある 16 曲のうち 7 曲で同じ旋律の曲を組にできていなかった
  (T53 は 72 組。BWV 185.06 と 177.05a/b、97.09 と 13.06 などの組)
- 準備(読み込み・符号・取り込み 2 組)は 30 秒

### 6.4 結果のファイルの形

`<出力>/<楽譜のファイル名(拡張子なし)>.<流れ>.tsv`(BCMCL は Algorithm_D の名前。楽曲分析アプリの IDyOM のタブが楽譜のファイル名で探すため)。1 行目が `# music-analyzer IDyOM result`、
続く `# 項目: 値` の行に楽譜・流れ・予測する観点・使う観点・モデル・IDyOM の版・学習データ(この曲を含まない分割の曲名の並びの SHA-1 と全曲の SHA-1)・分割・時刻の約束・調・作成の時刻。
列は event(出来事の番号)・onset・dur(四分音符の数、楽譜の頭が 0)・pitch(音高か符号)・label(和音名、和声は音高を _ でつないだもの)・note_ids(鳴っている音符 ID)・
new_ids(その時刻に鳴り始めた音符 ID)・phrase・ic・entropy・probability。1 行目の印があるファイルだけを上書きし、それ以外は上書きしない(`files.FileExists`)

## 7. 交差検証による設定の選択(T49、2026-12-10)

### 7.1 やり方

- 分け方を 2 つ並べた: **組を守る 10 分割**(grouped。6.3 の 65 組を GroupKFold と同じ決め方で配る。`data/resampling/<データセット>-10.resample.gz` を自分で書いた)と、
  **IDyOM の既定の乱数の 10 分割**(idyom。組を守らない。T47 と同じ)。設定は grouped の値だけで選ぶ
- 値は曲ごとの平均 IC の平均(bit、IDyOM の要約と同じ)。エントロピーは出来事の平均。PEDB は使っていない
- 旋律・バスの観点: IDyOM 1.8 の自動選択(`select.lisp`。`viewpoint-selection:dataset-viewpoint-selection`、前向き・後ろ向きの山登り、BOTH+、連結は 2 つまで)。
  **候補の観点は 10 に絞った**: 音高 cpitch・cpint・cpintfref・contour・cpintfip・cpint-size と、時間 ioi・dur・dur-ratio・fib(Pearce 2005 の候補はもっと多い)。
  単独で 10、連結で 45 の候補。1 回の評価は 5〜50 秒で、3 つ(旋律 grouped・バス grouped・旋律 idyom)を並べて 4 時間動かし、**観点の数ごとの改善が 0.005 bit 未満になった所で打ち切った**
  (山登りは終わっていない。打ち切りの時点の最良の系を使う。評価した系は旋律 421・バス 378。改善の経過は 7.3)
- 和声の観点: IDyOM の和声(`:texture :harmony`)は h-cpitch(4 声の音高の組。3,441 種類)だけを予測でき、導出の観点(pc-set・root-pc など)を source にすると T47 の見積もりで
  1 つのモデルに数時間かかるので試していない。IDyOM 1.8 の自動選択は texture を渡さないので、和声には使えない。代わりに切り口・和音名を整数にして渡す形(6.2)を比べた。
  調の主音からの相対(_rel: 集合・和音名の根音を主音からの半音数にしたもの。調を移しても同じ符号になる)も足した
- 旋律の観点の記法: `(a b)` は a と b の連結。cpintfip は曲の最初の音からの音程、fib は小節の頭か、dur-ratio は前の音との音価の比

### 7.2 比較表(曲ごとの平均 IC、bit。grouped / idyom)

| 流れ | 使う観点 | STM | LTM | BOTH+ | 出来事 |
|---|---|---|---|---|---|
| 旋律 | cpitch | 3.095 | 2.562 / 2.283 | 2.283 / 2.183 | 6,215 |
| 旋律 | 手の 4 つ(cpitch cpint cpintfref (cpint cpintfref)) | — | 2.253 / 1.832 | 1.970 / 1.817 | |
| 旋律 | 手の 5 つ(時間との連結を足す) | — | — | 1.795 / 1.583 | |
| 旋律 | **選んだ系(grouped、8 つ)** | 2.884 | 2.136 / 1.506 | **1.656** / 1.428 | |
| 旋律 | idyom の分け方で選んだ系(8 つ) | — | 2.147 / 1.501 | 1.662 / 1.429 | |
| バス | cpitch | 4.092 | 2.969 / 2.759 | 2.875 / 2.796 | 7,411 |
| バス | 手の 4 つ | — | 2.607 / 2.434 | 2.552 / 2.481 | |
| バス | **選んだ系(grouped、7 つ)** | 3.698 | 2.388 / 2.162 | **2.254** / 2.152 | |
| 和声 h-cpitch(4 声の切り口) | h-cpitch | 11.554 | **9.704** / 8.880 | 10.660 / 10.492 | 9,445 |
| 切り口の音高クラスの集合 | 整数(373 種類) | 6.817 | 5.583 / 5.157 | 5.959 / 5.856 | 9,445 |
| 同、主音からの相対 | 整数 | 6.646 | **5.038** / 4.590 | 5.376 / 5.250 | 9,445 |
| 和音名 A | 整数(109) | 5.984 | 5.398 / 5.103 | 5.388 / 5.335 | 4,515 |
| 和音名 B | 整数(109) | 5.194 | 4.448 / 4.151 | 4.382 / 4.312 | 6,624 |
| 和音名 C(= D) | 整数(108) | 5.091 | 4.312 / 4.023 | 4.254 / 4.186 | 6,591 |
| 和音名 D、主音からの相対 | 整数 | 4.907 | **3.832** / 3.518 | 3.837 / 3.740 | 6,591 |

- 旋律の選んだ系: `((cpint ioi) (cpintfip fib) (cpintfip dur-ratio) (cpitch cpintfref) (cpint dur) (cpintfref dur) (cpint fib) (cpintfip dur))`。
  バス: `((cpitch dur) (cpint cpintfref) (cpintfref dur-ratio) (cpint dur-ratio) (cpintfip dur) (cpitch cpintfref) (cpint dur))`。
  どちらも音高と音価・拍の連結が多い(Pearce 2005 の選んだ系も音価・拍と組み合わせた観点を含む)。idyom の分け方で選んだ系も grouped で 1.662 と、grouped で選んだ系とほぼ同じ
- **組を守ると LTM が大きく悪くなる**: 旋律 cpitch で 2.28 -> 2.56(+0.28)、選んだ系で 1.51 -> 2.14(+0.63)。同じ旋律の別の和声づけが学習側にあると、音価まで連結した観点は旋律を
  そのまま覚えてしまう。BOTH+ の差は 0.1〜0.23 と小さい(STM が補う)。**T47 の手の系 1.92 bit が Pearce の 1.953 より低かったのは、組を守らない分け方(と器楽のパートの混入)のためと考えられる**。
  組を守ると同じ手の系は 1.970 bit で、Pearce(2005)の 1.953 bit(BWV 253〜438 の 185 曲、観点を選んだ系)とほぼ同じ。選んだ系の 1.656 bit はそれより低い(曲集・候補の観点が違い、
  同じ交差検証で選んで測っているので少し楽観的)
- 和声: h-cpitch は STM・BOTH+ より LTM が良い(声部の配置まで当てるのでアルファベットが大きく、曲の中では学べない。BOTH+ の組み合わせが STM の平らな分布に引っぱられる)。
  集合・和音名も、相対にすると 0.4〜0.6 bit 下がる(調を移した同じ進行を同じものとして学べる)。相対の流れでは LTM と BOTH+ がほぼ同じか LTM が良い
- 表し方(アルファベット)・出来事の数が違う IC どうしは比べない(evaluation_policy.md)

### 7.3 選択の経過(grouped、BOTH+。観点の数ごとの最良)

| 観点の数 | 旋律 | バス |
|---|---|---|
| 1 | 1.929 (cpintfip dur) | 2.574 (cpint dur) |
| 2 | 1.762 | 2.348 |
| 3 | 1.703 | 2.305 |
| 4 | 1.692 | 2.275 |
| 5 | 1.673 | 2.262 |
| 6 | 1.662 | 2.260 |
| 7 | 1.659 | 2.254 |
| 8 | 1.656 | — |

### 7.4 選んだ設定(結果のファイル)

| 流れ(ファイルの .<流れ>.tsv) | 予測する観点 | 使う観点 | モデル | 曲ごとの平均 IC |
|---|---|---|---|---|
| melody | cpitch | 旋律の選んだ系 | BOTH+ | 1.656 |
| bass | cpitch | バスの選んだ系 | BOTH+ | 2.254 |
| harmony(4 声の切り口) | h-cpitch | h-cpitch | LTM | 9.704 |
| harmony_pcset_rel(切り口の音高クラスの集合、主音からの相対) | 符号 | — | LTM | 5.038 |
| chord_d_rel(和音名 D、主音からの相対) | 符号 | — | LTM | 3.831 |
| chord_a・chord_b・chord_d(和音名、算法の比較用) | 符号 | — | BOTH+ | 5.388・4.382・4.254 |

- `output/score_analysis/idyom/bcmcl/<楽譜のファイル名>.<流れ>.tsv`(123 曲 × 8 = 984 ファイル)。各コラールの値はそのコラールを含まない分割(grouped)で学習したモデルの予測。
  chord_c は chord_d と同じなので書いていない
- 和声の主には harmony_pcset_rel と chord_d_rel を勧める(h-cpitch は声部の配置の驚きが大きく混ざる。T50 の画面では切り替えられる。note_table の列は chord_d_rel。9 節)
- 作業のフォルダ(データベース・分け方・runs.tsv・選択のキャッシュ)は scratchpad に置いた。作り直すときは `idyom_analyze.py prepare` -> `run`・`select` -> `write` -> `summary`
  (選択は数時間かかる。選んだ系は上の表から `--source` に渡せばよい)

## 8. 曲集の見通し(T49、選んだ設定の結果から)

### 8.1 位置ごとの IC(出来事の平均、bit)

| 位置 | 旋律 | バス | h-cpitch | 集合(相対) | 和音名 D(相対) |
|---|---|---|---|---|---|
| すべて | 1.654 | 2.252 | 9.751 | 5.076 | 3.855 |
| 曲の最初 | 3.424 | 3.914 | 10.883 | 5.029 | 3.812 |
| 句の頭(フェルマータの次) | **2.874** | **3.669** | 10.190 | 4.583 | 3.768 |
| フェルマータの 1 つ前 | 1.449 | 2.197 | 8.326 | 4.790 | 3.484 |
| 句の終わり(フェルマータ) | **1.118** | 1.956 | 7.785 | **2.977** | **2.254** |
| 曲の最後 | 0.666 | 1.743 | 6.147 | 2.074 | 1.758 |
| 小節の頭 | 1.783 | 2.374 | 9.555 | 4.256 | 3.508 |
| 拍の頭(小節の頭以外) | 1.705 | 2.312 | 9.772 | 4.693 | 3.759 |
| 拍の裏 | 1.085 | 1.980 | 9.823 | 5.957 | 4.925 |

- 数: 旋律の句の終わり 726・句の頭 608(バスはバスのフェルマータで 730・609)。和声・和音名の句の印は旋律のフェルマータの時刻を写したもの(6.2、`phrase_marks`)
- **句の終わり(フェルマータ)は予測しやすく、句の頭は驚きが大きい**: 旋律で 1.12 と 2.87 bit、バスで 1.96 と 3.67 bit。和声の集合・和音名でも句の終わりが最も低い(終止の和音は予想される)。
  句の頭は新しい句の始まりの音の選び方が自由なため。曲の最後はさらに低い(旋律 0.67 bit。主音に終わる)
- 拍の裏の旋律は IC が低い(経過音・刺繍音で次の音が決まりやすい)が、和声は拍の裏で驚きが大きい(経過音が作る切り口・和音名は珍しい)。小節の頭の和声は拍の頭より予測しやすい
- エントロピー(予測の不確かさ)も句の頭で高く(旋律 2.13・バス 3.14)、句の終わりで低い(旋律 1.59)

### 8.2 曲ごとの平均 IC

| 流れ | 曲ごとの平均 | 曲の間の標準偏差 | 最も低い曲 | 最も高い曲 |
|---|---|---|---|---|
| 旋律 | 1.656 | 0.542 | BWV 97.09(0.39) | BWV 461(2.76) |
| バス | 2.254 | 0.463 | BWV 177.05b(0.69) | BWV 153.09(3.27) |
| h-cpitch | 9.704 | 0.791 | BWV 154.03(7.52) | BWV 244.10(11.76) |
| 集合(相対) | 5.038 | 0.485 | BWV 67.07(3.66) | BWV 185.06(6.34) |
| 和音名 D(相対) | 3.831 | 0.495 | BWV 67.07(2.55) | BWV 93.07(4.99) |

- 旋律の IC が特に低い曲(97.09・177.05b・244.44・244.54 など、0.4〜0.7 bit)は、別の分割に音程の列の比 0.59〜0.67 の旋律がある(組の閾値 0.7 未満)。
  ただし関係のないコラールどうしでも比は 0.6 前後になり(別の分割に 0.5 以上の旋律がある曲は 121)、閾値では切り分けにくい。同じ旋律の変形が漏れている可能性は残る(人は確かめていない)

### 8.3 和音名の算法による違い

すべての算法に和音名のある 4,482 の位置だけで平均した IC(BOTH+): A 5.368・B 5.073・C(= D)4.950 bit。同じ位置で A と B の和音名はすべて同じ、A・B と D の一致は 92.1%。
同じ和音名の位置でも、A は和音名のない切り口を飛ばして列が短く(4,515)、前後の文脈が違うので IC が高い(B との差 0.30 bit は文脈だけの違い)。
C・D は掛留・非和声音の扱いで和音名が変わる所(7.9%)があり、B より 0.12 bit 低い(どの和音名の変化が効いているかは確かめていない)。C と D の 1 つ目の和音名は同じ(6.3)

## 9. 楽曲分析アプリの IDyOM のタブと音符ごとの表の列(T50、2026-12-10)

結果の TSV(8 節までで作ったもの)を、画面と note_table から**読むだけ**で使う。解析は `scripts/score/idyom_analyze.py`。

### 9.1 結果のファイルと音符の対応(music_io/idyom.py)

- 置き場所: `<分析の置き場所>/idyom/<組>/<楽譜のファイル名(拡張子なし)>.<流れ>.tsv`(`find_results`。サブフォルダを下まで探し、直下も見る。組は bcmcl・pedb など。
  流れの名前に `.` は含めない)。BCMCL は Algorithm_D の楽譜のファイル名、PEDB は演奏フォルダの xml のファイル名(T54)
- 出来事 -> 楽譜の位置(`event_spans`): 行の new_ids(なければ note_ids)の音符の楽譜の位置の最小。MusicXML の読み込みでタイの続きの音符は落ちるので、
  その音符の ID しかない行(BCMCL の和音名で 1 曲に数か所)は、行の onset から求める(分かる行の「楽譜の位置 − onset」の中央値で補う。弱起の空白の差)。
  BWV 10.07a の chord_d_rel で確かめた(補う前は 53 行のうち 6 行が位置なし、補った後は 0。旋律・バス・harmony は全行で位置が分かる)
- 音符への割り当て(`values_by_note`): 旋律・バスは行の note_ids の音符に(1 つの音符が 1 つの出来事)。和声・和音名の流れは、**その音符の発音の位置を含む出来事**
  (出来事の頭 <= 位置 < 出来事の終わり。終わりは頭 + dur を次の出来事の頭で切る)の値。4 声の切り口の流れでは、音符が鳴り始める切り口の値になる
  (伸びている音符は鳴り始めの切り口のまま)。和音名の流れの出来事は、和音名の付いた切り口だけ(付かない切り口は飛ばしてある)ので、その間の音符には値が付かないことがある

### 9.2 note_table の列

| 列 | 内容 |
|---|---|
| idyom_melody_ic・idyom_melody_entropy | 旋律の出来事のその音符の IC・エントロピー(bit)。旋律でない音(内声など)は空 |
| idyom_bass_ic・idyom_bass_entropy | バスの出来事のその音符 |
| idyom_harmony_ic・idyom_harmony_entropy | その音を含む切り口・和音の値 |

- **和声に使う流れ**: 既定は **chord_d_rel**(和音名 D の根音・種類を、調の主音からの相対の整数にして学習したもの。T49 の勧め。`music_io.idyom.HARMONY_STREAM`)。
  harmony_pcset_rel も勧められる(切り口の音高クラスの集合。4 声の切り口なので音符ごとの値になる)が、和音名の流れのほうが LTM の平均 IC が低く(3.831 対 5.038 bit)、
  PEDB では T53 の (b') の和音名と同じ符号にそろえる(T54)ので、これにした。`note_columns(…, harmony_stream=)` で替えられる(ファイルの列の名前は変わらない。どの流れを使ったかは呼ぶ側の記録)
- 結果のファイルがなければ列は空(行に値を足さない)。`note_table.analyze` と `analyze_midi` は `idyom_dir`(既定 `<harmony_dir>/idyom`)を取る。
  読み込みは `music_io.idyom.note_columns(idyom_dir, xml_path)`(楽譜の MusicXML を読み直すので、結果がないとき以外はわずかに遅くなる。BCMCL の 1 曲で 0.02 秒)
- 列は COLS の最後に足した(COLS を使う検査・スクリプトの先頭の列の並びは変わらない)

### 9.3 画面

楽曲分析アプリの IDyOM のタブ([app_spec.md](app_spec.md) の「IDyOM のタブ」)と、演奏の分析アプリの IDyOM の帯([../performance/app_spec.md](../performance/app_spec.md))。
どちらも同じ結果のファイルを読むだけ。BCMCL の BWV 10.07a(組を守る分割の 7 番目)の位置ごとの平均(和声は自動の推定): 旋律の全体 2.14 bit(43 出来事)、
フェルマータ 1.05 bit(3)、バスの全体 2.58、chord_d_rel の全体 4.03・フェルマータ 1.07。8.1 の曲集の表と同じ向き(句の終わりで低い)で、画面の数字は
ファイルから数え直した値と一致した。

## 10. 出典

- BCMCL: Ju, Y. ほか (2020). Automatic Chord Labelling: A Figured Bass Approach. *Proceedings of the 7th International Conference on
  Digital Libraries for Musicology (DLfM 2020)*(題と会議は BCMCL の README による。著者の全員は論文で確かめる)。
  データ: https://github.com/juyaolongpaul/BCMCL (v1.0、CC BY 4.0)。リポジトリには入れず、直下のリンク `BCMCL/` で読む
- IDyOM: https://github.com/mtpearce/idyom(v1.8、GPL-3)。Pearce, M. T. (2005). *The Construction and Evaluation of Statistical Models of Melodic Structure
  in Music Perception and Composition*. Doctoral dissertation, City University London. Pearce, M. T. (2018). Statistical learning and probabilistic prediction
  in music cognition: mechanisms of stylistic enculturation. *Annals of the New York Academy of Sciences*, 1423, 378–395.
  Pearce, M. T. (2025). *Learning to listen, listening to learn*. Oxford University Press
- 多重の観点のモデル: Conklin, D., & Witten, I. H. (1995). Multiple viewpoint systems for music prediction. *Journal of New Music Research*, 24(1), 51–73。
  和声の切り口(full expansion): Conklin, D. (2002). Representation and discovery of vertical patterns in music. *ICMAI 2002*
