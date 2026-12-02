#!/usr/bin/env python3
"""発音時刻の候補の手法の評価: 採譜 GUI(annotator)で人が確かめた発音時刻(project.json の onset_checks)と比べる

複数のプロジェクトの onset_checks を集め、手法ごと(model / kong_peak / partial_flux / broadband_flux)に
候補時刻 − 人が付けた時刻 の差を、全体・録音ごと・ベロシティの段階ごとに要約する。
「判定できない」と「確認の後に動いた」(moved_after_check)の記録は除く。
録音は source.json の SHA-1 で見分ける(同じ録音の別のプロジェクトはまとめる)。なければプロジェクトの名前。

列(差は ms。候補のある音の中で計算し、候補なしは別に割合を出す):
  件数      使える確認の数    候補なし  候補を出せなかった割合
  ずれ      差の中央値(一定のずれ。負なら候補が人の時刻より早い)   早い  候補が早い音の割合
  |差|中央値 / |差|90% / ±10ms   差の絶対値の中央値・90%点・±10ms 以内の割合
  ばらつき中央値 / ばらつき90% / ずれ除き±10ms   一定のずれ(その集まりの中央値)を引いた後の同じ値

使い方: python3 scripts/transcribe/eval_onset_methods.py [--projects output/annotator] [プロジェクト名 ...]
        [--out 結果.csv] [--vel-edges 48,80]
手法の調整(しきい値など)に使う場合は、録音(曲・奏者)単位で分け、調整に使った録音で精度を測らないこと
"""
import argparse
import csv
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from piano_transcribe import onset_eval as oe  # noqa: E402

COLUMNS = [('n', '件数', 'd'), ('missing', '候補なし', '%'), ('bias_ms', 'ずれ', 'ms'), ('early', '早い', '%'),
           ('abs_median_ms', '|差|中央値', 'ms'), ('abs_p90_ms', '|差|90%', 'ms'), ('within', '±10ms', '%'),
           ('resid_median_ms', 'ばらつき中央値', 'ms'), ('resid_p90_ms', 'ばらつき90%', 'ms'),
           ('resid_within', 'ずれ除き±10ms', '%')]


def load_project(d):
    """(録音の識別, 録音の名前, 使える記録のリスト, 除いた件数 {unclear, moved})。project.json か確認がなければ None"""
    pj = os.path.join(d, 'project.json')
    if not os.path.exists(pj):
        return None
    body = json.load(open(pj, encoding='utf-8'))
    checks = body.get('onset_checks') or {}
    if isinstance(checks, list):
        checks = {c.get('id'): c for c in checks if isinstance(c, dict)}
    if not checks:
        return None
    src = {}
    try:
        src = json.load(open(os.path.join(d, 'source.json'), encoding='utf-8'))
    except (OSError, ValueError):
        pass
    name = os.path.basename(os.path.normpath(d))
    recs = [c for c in checks.values() if isinstance(c, dict)]
    sha = src.get('sha1') or next((c.get('audio_sha1') for c in recs if c.get('audio_sha1')), None)
    label = os.path.basename(src.get('path') or '') or name
    skipped = dict(unclear=sum(1 for c in recs if c.get('unclear')),
                   moved=sum(1 for c in recs if c.get('moved_after_check') and not c.get('unclear')))
    return (sha or name), label, [c for c in recs if oe.usable(c)], skipped


def project_dirs(root, names):
    if names:
        return [n if os.path.isdir(n) else os.path.join(root, n) for n in names]
    return sorted(os.path.join(root, n) for n in os.listdir(root) if os.path.isdir(os.path.join(root, n)))


def evaluate(dirs, vel_edges=oe.VEL_EDGES):
    """行のリスト: dict(scope, group, method, **summarize の値) と、録音ごとの情報"""
    recordings = {}  # 識別 -> dict(label, projects, records, unclear, moved)
    for d in dirs:
        got = load_project(d)
        if got is None:
            continue
        key, label, recs, skipped = got
        r = recordings.setdefault(key, dict(label=label, projects=[], records=[], unclear=0, moved=0))
        r['projects'].append(os.path.basename(os.path.normpath(d)))
        r['records'] += recs
        r['unclear'] += skipped['unclear']
        r['moved'] += skipped['moved']
    groups = [('全体', '全体', [c for r in recordings.values() for c in r['records']])]
    for r in recordings.values():
        groups.append(('録音', r['label'] + (f"({'・'.join(r['projects'])})" if r['label'] not in r['projects'] else ''),
                       r['records']))
    allrecs = groups[0][2]
    bands = {}
    for c in allrecs:
        bands.setdefault(oe.vel_band(c.get('vel'), vel_edges), []).append(c)
    order = [oe.vel_band(v, vel_edges) for v in (0, vel_edges[0], vel_edges[1])] + ['不明']
    groups += [('ベロシティ', b, bands[b]) for b in order if b in bands]
    rows = []
    for scope, group, recs in groups:
        for m in oe.EVAL_METHODS:
            d, missing = oe.method_diffs(recs, m)
            rows.append(dict(scope=scope, group=group, method=m, **oe.summarize(d, missing)))
    return rows, recordings


def fmt(v, kind):
    if v is None:
        return '-'
    if kind == 'd':
        return str(v)
    if kind == '%':
        return f'{v * 100:.0f}%'
    return f'{v:+.1f}' if kind == 'ms' and v < 0 else f'{v:.1f}'


def print_table(rows, recordings):
    print('録音: ' + ', '.join(f"{r['label']} 使える {len(r['records'])} 音(判定できない {r['unclear']}・確認の後に動いた {r['moved']} を除く)"
                              for r in recordings.values()))
    head = ['範囲', '手法'] + [c[1] for c in COLUMNS]
    table = [[f"{r['scope']}: {r['group']}", r['method']] + [fmt(r[k], kind) for k, _, kind in COLUMNS] for r in rows]
    width = [max(_w(x) for x in col) for col in zip(head, *table)]
    line = lambda cells: '  '.join(c + ' ' * (w - _w(c)) for c, w in zip(cells, width))  # noqa: E731
    print(line(head))
    prev = None
    for cells in table:
        if prev is not None and cells[0] != prev:
            print()
        print(line(cells))
        prev = cells[0]


def _w(s):
    """表示の幅(全角は2)"""
    import unicodedata
    return sum(2 if unicodedata.east_asian_width(ch) in 'WF' else 1 for ch in s)


def main(argv=None):
    ap = argparse.ArgumentParser(description='発音時刻の候補の手法を、人が確かめた時刻と比べる')
    ap.add_argument('projects_names', nargs='*', metavar='プロジェクト名', help='省略すると --projects の下のすべて')
    ap.add_argument('--projects', default='output/annotator', help='プロジェクトのフォルダ(annotator.py と同じ)')
    ap.add_argument('--out', help='結果の CSV')
    ap.add_argument('--vel-edges', default=','.join(map(str, oe.VEL_EDGES)), help='ベロシティの段階の境(2つ)')
    a = ap.parse_args(argv)
    edges = tuple(int(v) for v in a.vel_edges.split(','))
    if len(edges) != 2:
        ap.error('--vel-edges は 2つの値(例: 48,80)')
    rows, recordings = evaluate(project_dirs(a.projects, a.projects_names), edges)
    if not recordings:
        print('onset_checks のあるプロジェクトがありません')
        return rows
    print_table(rows, recordings)
    if a.out:
        with open(a.out, 'w', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=['scope', 'group', 'method'] + [c[0] for c in COLUMNS] + ['n_cand'])
            w.writeheader()
            for r in rows:
                w.writerow({k: r.get(k) for k in w.fieldnames})
        print(f'CSV: {a.out}')
    return rows


if __name__ == '__main__':
    main()
