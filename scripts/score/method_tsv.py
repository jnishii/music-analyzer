#!/usr/bin/env python3
"""和声・調・終止・句の推定の手法ごとの結果を、共通の形(T31 の分析の TSV)に書き出す(比べるため。T34)

使い方:
  python3 scripts/score/method_tsv.py auto [楽譜.xml ...]                 # 自作の自動分析(T31 の終止の選び方。既定)
  python3 scripts/score/method_tsv.py auto-phrase-cadence [楽譜.xml ...]  # 自作で、終止を句の境界で選ぶもの(T32 の試み)
  python3 scripts/score/method_tsv.py lbdm [楽譜.xml ...]                 # 物差し: 句の境界だけ(LBDM。T37、baseline_methods.py)
  python3 scripts/score/method_tsv.py music21 [楽譜.xml ...]              # 物差し: 調・和声だけ(music21。T37)
  python3 scripts/score/method_tsv.py music21-simple [楽譜.xml ...]       # 同上で、拍の頭と長い音だけで和音を決めるもの
  python3 scripts/score/method_tsv.py ha_direct[-<単位>][-<まとめ方>][-<1 音の切り口>] [--units [<フォルダ>]] [楽譜.xml ...]
                                                                       # (b') 和音名を直接当てる DNN(T53、score_analysis/chord_dnn.py・chord_units.py)
  python3 scripts/score/method_tsv.py ha_rule_e[-<単位>] --result <Algorithm_E の出力のフォルダ> [楽譜.xml ...]   # (a) Algorithm E(T53)
  python3 scripts/score/method_tsv.py <手法名> --result <結果のファイルかフォルダ> [楽譜.xml ...]   # 外部の手法の結果
  楽譜を指定しなければ PEDB のすべての楽譜(演奏フォルダの *.xml)。--data で PEDB の場所を変えられる
出力: <out>/<手法名>/<楽譜のファイル名(拡張子なし)>.harmony.tsv(既定の out は output/score_analysis/methods)
  形は harmony.py の TSV と同じ(harmony.read で読める)。頭に「# 手法: …」の行を足す。
  すでにあるファイルは、自動の出力のまま(auto-sha1 が合う)なら書き直す。人が直したものは --overwrite のときだけ(.bak を残す)
  比べるのは scripts/score/compare_methods.py
  中身は src/score_analysis/methods.py(T44 で移した。楽曲分析アプリの手法のタブと共有)。このスクリプトは引数を読んで呼ぶだけ
  ha_rule_e と外部の手法の結果(--result)は、楽曲分析アプリの手法のタブの「結果のファイルを読み込む」からも読み込める(T61)。
  --result で読んだ結果の TSV の頭には「# 読み込み元:」「# 読み込み日時:」を残す(アプリと同じ)

harmonic_analysis の和音名(T53。docs/score_analysis/harmonic_analysis.md の 5 節):
  単位(<単位>): slice(切り口)/ beat / half(半小節)/ measure(小節。省いたときの既定)。まとめ方(<まとめ方>、(b') だけ):
  prob(切り口ごとの確率 × 長さの和。既定)/ vote(切り口ごとに判定して長さの重みで多数決)/ pool(単位の中の音をまとめて 1 回判定)。例: ha_direct、ha_direct-half、ha_direct-slice、ha_rule_e
  1 音の切り口(<1 音の切り口>、(b') だけ。T55): none1(まとめるときに除き、1 音だけの単位は和音なし。既定)/ carry1(同じく除き、前の和音を引き継ぐ)/
  pool1(同じく除き、1 音だけの単位は中の音をまとめて判定)/ keep1(除かない。T53 の ha_direct と同じ)。--units を付けると、楽曲分析アプリで付けた楽譜ごとの単位の指定(<フォルダ>/<楽譜名>.units.tsv。
  既定のフォルダは output/score_analysis)を使う(ファイルのない楽譜は手法名の単位・まとめ方)。判定は楽曲分析アプリと同じ score_analysis/chord_units.py で、
  同じ指定なら同じ結果になる
  和音名(根音 + 種類)だけを出す手法なので、調は自作の自動分析(harmony.py)の局所の調を単位の頭で借り、ローマ数字はそれと単位の頭の最低音
  (和音の音のときだけ転回形にする)から harmony.roman_numeral で作る。TSV の chord の列は和音名(analysis_tsv.SYMBOL の書き方。
  music21 の B/o7 は Bm7b5、F#o は F#dim、B-M7 は Bbmaj7、C+ は C+)。終止・句は推定しない

外部の手法の結果の入口(--result): 外部の手法は、このリポジトリの環境では動かさない(依存が重い・Python の版が合わない)。
別の環境で動かした結果を、まず次の「ラベルの表」(TSV か CSV、1 行目が列名)にしてから、このスクリプトで読む。
手法ごとの出力(AugmentedNet の *_annotated.csv、ChordGNN・AnalysisGNN の注釈つき MusicXML や CSV など)からこの表への変換は、
手法を選んで動かすときに CONVERTERS に関数を足す(関数は (結果のパス, 楽譜のパス) -> 行のリスト。行は下の列の dict)
  位置: bar と beat(MusicXML の measure の number と、小節の中の位置。四分音符単位で頭が 1)か、
        offset(曲頭からの四分音符の数。music21 の offset と同じ。弱起の小節も含めて曲頭が 0)
  key:      局所の調。C, f#, Bb(大文字=長調、小文字=短調)か、'C major' / 'f# minor' / 'C:' / 'f#:' の形
  roman:    ローマ数字。このリポジトリの書き方(harmony.roman_numeral)に合わせる:
            大文字=長三和音・小文字=短三和音、o=減、ø=半減七、+=増、M=長七(IM7)。転回形は 6 64 7 65 43 42。副次は V7/V, viio7/ii。
            短調の音度は自然短音階から(III=短3度上、VI=短6度上、VII=短7度上)。ただし vii(小文字)は導音の和音。
            半音階の和音は bII, bVI, #IV など。増六の和音(It6 など)は比べられない(根音が決まらないものとして数える)
  cadence:  (任意)PAC / IAC / HC / DC / EC / PC。その位置に到着する終止
  phrase:   (任意)空でなければ、その位置から句が始まる。列がなければ「句の推定なし」として扱う
  同じ key と roman が続く行は 1 行にまとめる(時間の格子ごとに出す手法の結果でもよい)
"""
import argparse
import glob
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from music_io import pedb  # noqa: E402
from score_analysis import chord_dnn, chord_units, methods  # noqa: E402,F401
from score_analysis.methods import (BASELINE, BUILTIN, CONVERTERS, DEFAULT_OUT, HA_DIRECT, HA_RULE_E, MISSING,  # noqa: E402,F401
                                    SINGLE_TOKENS, _key, chord_rows, find_result, ha_direct_rows, ha_direct_units,
                                    ha_options, ha_options3, ha_rule_e_rows, ha_rule_e_units, is_ha, method_path,
                                    read_ha_xml, read_labels, roman_of, rows_to_harmony, run_builtin, to_text, write)


def main(argv=None):
    ap = argparse.ArgumentParser(description='手法ごとの和声・調・終止・句の推定を、共通の TSV に書き出す')
    ap.add_argument('method', help='手法の名前(auto、auto-phrase-cadence、lbdm、music21、music21-simple、または外部の手法の名前)')
    ap.add_argument('xml', nargs='*', help='楽譜(MusicXML / .mxl)。省略すると PEDB のすべての楽譜')
    ap.add_argument('--result', help='外部の手法の結果(1 曲ならファイル、複数ならフォルダの中の <楽譜名>.tsv / .csv)')
    ap.add_argument('--format', default='labels', choices=sorted(CONVERTERS), help='外部の手法の結果の形(既定: labels)')
    ap.add_argument('--note', default='', help='TSV の頭に書く手法の説明(版・設定など)')
    ap.add_argument('--data', help='PEDBのフォルダ(既定: 環境変数 PEDB_DIR か リポジトリ直下の data)')
    ap.add_argument('--out', default=DEFAULT_OUT, help='出力フォルダ(既定: output/score_analysis/methods)')
    ap.add_argument('--overwrite', action='store_true', help='人が直したファイルも書き直す(元は .bak に残す)')
    ap.add_argument('--model', help="(b') ha_direct の重み(既定: 環境変数 CHORD_DNN_MODEL か models/ha_direct_bcmcl.npz)")
    ap.add_argument('--units', nargs='?', const='', default=None,
                    help="(b') ha_direct の単位の指定(T55)を楽譜ごとのファイル <フォルダ>/<楽譜名>.units.tsv から読む(楽曲分析アプリで付けたもの。"
                         'フォルダを省くと output/score_analysis)。ファイルのない楽譜は手法名の単位・まとめ方')
    a = ap.parse_args(argv)
    try:
        methods.check(a.method, a.result)
    except ValueError as e:
        ap.error(str(e))
    paths = a.xml or sorted(glob.glob(os.path.join(pedb.data_dir(a.data), '*-p[0-9]', '*.xml')))
    model = None
    if a.method.split('-')[0] == HA_DIRECT:
        try:
            model = chord_units.load_model(a.model)
        except FileNotFoundError as e:
            ap.error(str(e))
    c = methods.run(a.method, paths, a.out, a.overwrite, model, a.model, a.units, a.result, a.format, a.note)
    print(f"{a.method}: {c['n']} 曲、書いた {c['written']}、人が直したので書かなかった {c['edited']}"
          + (f"、結果がない {c['missing']}" if c['missing'] else '') + f" -> {os.path.join(a.out, a.method)}")


if __name__ == '__main__':
    main()
