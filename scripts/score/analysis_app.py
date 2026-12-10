#!/usr/bin/env python3
"""楽曲分析アプリを起動する(楽譜ごとの調・和声・終止・句をページの楽譜に重ねて見る・推定を比べる・楽譜の音を鳴らす)

使い方: python3 scripts/score/analysis_app.py [--port 8767] [--host 127.0.0.1] [--data PEDBのフォルダ] [--dir 楽譜の選択の起点]
                [--analysis output/score_analysis] [--methods <analysis>/methods] [--expert 専門家の注釈の置き場所]
                [--idyom <analysis>/idyom] [--chord-model models/ha_direct_bcmcl.npz]
                [--no-open] [--browser 名前]
        起動するとブラウザで http://127.0.0.1:8767/ を開く(--no-open で開かない)
        推定は 分析の TSV(<analysis>/<楽譜名>.harmony.tsv)・専門家の注釈・自動分析・手法ごとの結果(<methods>/<手法>/)
        注釈のある曲では、推定ごとの精度を compare_methods.py と同じ数え方で表にする
        手法のタブ(T44)では手法の一覧・作る・消すと、全楽譜の注釈との一致(compare_methods と同じ数え方)。リズムのタブ(T44)は読むだけ
依存: verovio(ページの楽譜の描画)
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from score_analysis import expert  # noqa: E402
from score_analysis.app import analysis, server  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compare_methods  # noqa: E402


def evaluate(xml, info, items):
    """推定ごとに注釈と比べた表(compare_methods.evaluate と row)。items: [{id, label, h, missing}]"""
    tpqn, notes, measures = analysis.read_score(xml)
    ref, gold_ph = expert.load_dcml(info['path'], measures, tpqn, expert.barmap_for(info, measures))
    rows = []
    for it in items:   # 句を推定しない手法は、analysis.load で句が None になっている
        r = compare_methods.evaluate(it['h'], tpqn, list(notes.values()), measures, ref, gold_ph)
        if '終止' in it['missing']:
            r['cad'] = None
        rows.append(dict(id=it['id'], cells=compare_methods.row(it['label'], info['piece'], r)[2:]))
    return dict(head=compare_methods.HEAD[2:], rows=rows, piece=info['piece'], title=info['title'],
                dev=info['piece'] in compare_methods.DEV)


def summarize(entries, names):
    """手法のタブ(T44): 注釈のある曲ごとに手法の結果を注釈と比べ、曲ごとと DEV・TEST の合計の表にする(compare_methods.main と同じ数え方)。
    entries: [{xml, info, items: [{id, label, h, missing}]}]、names: 手法の名前(結果のフォルダ)。同じ曲の楽譜が複数あれば 1 つにする"""
    # 同じ曲の楽譜が PEDB に複数あれば(奏者ごとの版など)、compare_methods.PIECES の楽譜を使う(compare_methods と同じ曲の数え方)
    pick = {}
    for e in entries:
        piece = e['info']['piece']
        want = compare_methods.PIECES.get(piece, ('',))[0]
        if piece not in pick or (want and e['xml'].replace(os.sep, '/').endswith(want)):
            pick[piece] = e
    order = list(compare_methods.PIECES)
    entries = sorted(pick.values(), key=lambda e: order.index(e['info']['piece']) if e['info']['piece'] in order else len(order))
    res, pieces = {}, []
    for e in entries:
        info = e['info']
        tpqn, notes, measures = analysis.read_score(e['xml'])
        ref, gold_ph = expert.load_dcml(info['path'], measures, tpqn, expert.barmap_for(info, measures))
        pieces.append(dict(piece=info['piece'], title=info['title'], dev=info['piece'] in compare_methods.DEV))
        for it in e['items']:
            r = compare_methods.evaluate(it['h'], tpqn, list(notes.values()), measures, ref, gold_ph)
            if '終止' in it['missing']:
                r['cad'] = None
            res[it['label'], info['piece']] = r
    rows = []
    for m in names:
        if not any((m, p['piece']) in res for p in pieces):
            continue
        for p in pieces:
            rows.append(dict(method=m, scope=p['piece'], cells=compare_methods.row(m, p['piece'], res.get((m, p['piece'])))[2:]))
        for part, dev in (('DEV 合計', True), ('TEST 合計', False)):
            rs = [res.get((m, p['piece'])) for p in pieces if p['dev'] == dev]
            ok = rs and all(r is not None for r in rs)
            rows.append(dict(method=m, scope=part, complete=bool(ok),
                             cells=compare_methods.row(m, part, compare_methods.total(rs) if ok else None)[2:]))
    return dict(head=compare_methods.HEAD[2:], pieces=pieces, rows=rows)


ap = argparse.ArgumentParser()
ap.add_argument('--port', type=int, default=8767)
ap.add_argument('--host', default='127.0.0.1')
ap.add_argument('--data', help='PEDBのフォルダ(既定: 環境変数 PEDB_DIR か リポジトリ直下の data)')
ap.add_argument('--dir', default=os.getcwd(), help='楽譜の選択の起点(既定は起動したフォルダ)')
ap.add_argument('--analysis', help='分析の TSV の置き場所(既定: output/score_analysis)')
ap.add_argument('--methods', help='手法ごとの結果の置き場所(既定: <analysis>/methods)')
ap.add_argument('--expert', help='専門家の注釈の置き場所(既定: 環境変数 HARMONY_EXPERT_DIR か <リポジトリ>/expert)')
ap.add_argument('--idyom', help='IDyOM の結果の置き場所(既定: <analysis>/idyom。IDyOM のタブ)')
ap.add_argument('--chord-model', help="(b') ha_direct の重み(既定: 環境変数 CHORD_DNN_MODEL か models/ha_direct_bcmcl.npz。"
                                        '和声のタブの判定の単位。T55)')
ap.add_argument('--no-open', action='store_true', help='ブラウザを自動で開かない')
ap.add_argument('--browser', help='開くブラウザの名前(webbrowser が知っているもの。例: safari, chrome)')
a = ap.parse_args()
if not os.path.isdir(a.dir):
    ap.error(f'--dir のフォルダがありません: {a.dir}')
server.serve(a.port, a.host, not a.no_open, a.browser, data=a.data, dir=a.dir, analysis_dir=a.analysis,
             methods_dir=a.methods, expert_dir=a.expert, evaluate=evaluate, idyom_dir=a.idyom, chord_model=a.chord_model,
             summarize=summarize)
