"""楽譜を手がかりにした採譜の補正の提案(統合 GUI のサーバー側)

採譜の結果(人の修正を含む)を楽譜と対応付け、違いごとに「録音の根拠」と「提案」を付ける。
提案は自動では当てはめない。PEDB での検証(scripts/transcribe/eval_score_autofix.py)で、どの規則も
黙って直せるほど正しくなかったため(楽譜にない音の追加 73%、削除 79〜91%、TEST)。人が1件ずつ、
またはまとめて受け入れる。

  抜け       楽譜から予測した時刻の ±100ms で、その音高の発音の手がかりを探す(refine.find_onset)。
             足す音の発音時刻・ベロシティ(方法 A)・離鍵を提案する。手がかりの強さを信頼度とする
  余分       再検出(同じ音高の直前の音が 30ms 以内に終わっている)/ 倍音(1〜2 オクターブ・12度下の音が ±50ms)/
             その他 に分ける。信頼度は、その位置の発音の出力の山(peak)の段ごとの検証での正しさ。peak ≥ 0.9 は本物の可能性が
             高いので提案しない。それ以外は削除を提案する(直前の同じ音が 30ms 以内に終わっていれば、その音とつなぐ提案)
  弾き間違い 楽譜の音高と弾いた音高のどちらに発音の手がかりが強いかを比べ、楽譜の音高への変更を提案する
  リズム     提案なし(演奏の表現として扱う)
"""
import numpy as np

from alignment import align, notation
from music_io import musicxml

from .. import refine

# 余分な音を消すのが正しかった割合を、その音の位置の発音の出力の山(peak: ±30ms の reg_onset_output の最大)の段ごとに
# (PEDB の TEST 77演奏・2,728 音、scripts/transcribe/eval_extra_removal.py、docs/extra_removal_evaluation.md)。
# 種類(再検出・倍音・その他)では正しさはほとんど分けられず、peak でほぼ決まる。peak ≥ 0.9 は 93% が本物なので消す提案をしない
DELETE_BY_PEAK = [(0.7, 0.983), (0.8, 0.873), (0.9, 0.493)]   # (peak の上限, 消すのが正しかった割合)
KEEP_PEAK = 0.9
# 抜けた楽譜の音を足すのが正しかった割合を、予測時刻 ±100ms の発音の手がかり(e)の段ごとに(PEDB の TEST、
# scripts/transcribe/eval_missing_recovery.py、docs/missing_recovery_evaluation.md の e ≥ τ の表から段ごとに求めた)。
# 抜けの候補の半分は奏者が弾いていない音(主に和音の内声)で、手がかりのない候補(e < 0.02)は足して正しいのが約 3 割
ADD_BY_EVIDENCE = [(0.02, 0.30), (0.05, 0.59), (0.1, 0.68), (float('inf'), 0.745)]   # (e の上限, 足すのが正しかった割合)
DELETE_LABEL = {'redetect': '再検出(1つの音が割れた)', 'harmonic': '倍音', 'other': 'その他'}
WEAK = 0.02   # これ未満は録音に発音の手がかりがない(refine.py と同じ)


def analyze(xml_path, notes, out):
    """notes: [{id, on, off, pitch, vel}], out: 採譜モデルのフレームごとの出力。
    戻り値: dict(diffs, measures, links, original_xml, performance_xml)
      links: 楽譜の音符と演奏音(notes の id)の対応 [{s: 楽譜の音符ID, n: 音の id, err: 0 か 1(音高の誤り)}]
      original_xml は音符に id(n-<音符ID>)を付けてある(画面で音符を探せるように)"""
    if not notes:
        raise ValueError('音がありません')
    arr = np.array([(n['on'], n['off'], n['pitch'], n['vel']) for n in notes], float)
    order = np.lexsort((arr[:, 2], arr[:, 0]))   # align.align の演奏音の番号はこの並び
    sk = arr[order]
    nid = lambda row: notes[int(order[row])]['id']
    tpqn, score, dups = musicxml.load_musicxml(xml_path)
    rows, miss = align.align(tpqn, score, dups, arr)
    diffs, place, orig_kind, measures, tpqn, tm = notation.compare(xml_path, rows, miss)
    beat_to_time = lambda b: float(np.interp(b, tm.b, tm.t)) if len(tm.b) > 1 else 0.0
    chords = {}   # 楽譜の同じ時刻の音の高さ(和音の内声かを見る。eval_missing_recovery.py と同じ)
    for n in score.values():
        if n['kind'] == 'chord':
            chords.setdefault(n['stime'], []).append(n['pitch'])

    out_diffs = []
    for d in diffs:
        item = dict(kind=d['kind'], measure=d['measure'], beat=float(d['beat']), desc=d['desc'], score_ids=d['ids'])
        if d['kind'] == 'missing':
            p = int(d['pitch'])
            pred = beat_to_time(d['score_beat'])
            t, e = refine.find_onset(out, p, pred, 0.1)
            strong = e >= WEAK
            t = t if strong else pred
            nxt = sk[(sk[:, 2] == p) & (sk[:, 0] > t + 0.03), 0]
            off = refine.find_offset(out, p, t, float(nxt.min()) if len(nxt) else None) if strong else t + 0.25
            vel = refine.velocity_at(out, p, t)   # 手がかりがなくても予測時刻で読む(方法 A。固定値より相関が高い。T24)
            conf = next(c for lim, c in ADD_BY_EVIDENCE if e < lim)
            # 文脈(T24: 弾かれていない側に効く手がかり)。和音の内声は奏者が省きやすく、同じ音高の音が鳴っている途中は
            # 打ち直しが録音に出にくい
            sn = score.get(d['ids'][0])
            ch = sorted(chords.get(sn['stime'], [p])) if sn else [p]
            inner = len(ch) >= 3 and ch[0] < p < ch[-1]
            sounding = bool(np.any((sk[:, 2] == p) & (sk[:, 0] < pred - 0.03) & (sk[:, 1] > pred)))
            ctx = [x for x, c in (('和音の内声', inner), ('同じ音高の音が鳴っている途中', sounding)) if c]
            item.update(key='missing:' + d['ids'][0], time=t, confidence=conf,
                        reason=f'録音の発音の手がかり {e:.2f}' + ('' if strong else '(ほぼなし。弾いていない音かもしれない)')
                               + f'(この段で足すのが正しかった割合 {conf:.0%})'
                               + (f'。{"・".join(ctx)}(弾かれていないことが多い)' if ctx else ''),
                        context=dict(inner=inner, sounding=sounding),
                        # 手がかりのない候補は足して正しいのが約 3 割なので、画面では「演奏どおり」を先に勧める
                        recommend='add' if strong else 'performance',
                        suggestion=dict(action='add', label='楽譜の音を足す',
                                        note=dict(on=t, off=float(off), pitch=p, vel=int(round(vel or 40)),
                                                  weak=not strong)))
        elif d['kind'] == 'extra':
            j = int(d['row'])
            on, pch = sk[j, 0], sk[j, 2]
            prev = np.flatnonzero((sk[:, 2] == pch) & (sk[:, 0] < on - 0.03) & (sk[:, 1] >= on - 0.03))
            harm = np.any(np.isin(pch - sk[:, 2], [12, 19, 24]) & (np.abs(sk[:, 0] - on) <= 0.05))
            cat = 'redetect' if len(prev) else ('harmonic' if harm else 'other')
            peak = float(refine.find_onset(out, int(pch), float(on), 0.03)[1])
            item.update(key='extra:' + nid(j), time=float(on), note_id=nid(j))
            if peak >= KEEP_PEAK:   # 録音にはっきり発音がある: 本物の可能性が高い(楽譜にない音を弾いた等)
                item.update(confidence=None, suggestion=None,
                            reason=f'{DELETE_LABEL[cat]}。ただし発音の出力の山 {peak:.2f} で、本物の可能性が高い'
                                   f'(検証で 93% が本物。提案なし)')
            else:
                conf = next(c for lim, c in DELETE_BY_PEAK if peak < lim)
                item.update(confidence=conf, reason=f'{DELETE_LABEL[cat]}。発音の出力の山 {peak:.2f}'
                                                    f'(この段で消すのが正しかった割合 {conf:.0%})',
                            suggestion=dict(action='delete', label='この音を消す'))
                # 1つの音が割れたもの(直前の同じ音が 30ms 以内に終わる): 消すより前の音とつなぐほうがよい
                # (ペダル中の音の終わりの誤差 602ms -> 18ms、発音は変わらない)。後ろの音とつなぐのは、発音を
                # 余分な音の早い時刻に変えてしまうので提案しない(T25)
                if len(prev):
                    k = int(prev[np.argmax(sk[prev, 0])])
                    item['suggestion'] = dict(action='merge', label='前の音とつなぐ', into=nid(k))
        elif d['kind'] == 'pitch':
            j = int(d['row'])
            on, played = sk[j, 0], int(sk[j, 2])
            sp = score[d['ids'][0]]['pitch']
            e_play = refine.find_onset(out, played, on, 0.05)[1]
            e_score = refine.find_onset(out, sp, on, 0.05)[1]
            conf = e_score / (e_score + e_play + 1e-9)
            item.update(key='pitch:' + d['ids'][0], time=float(on), note_id=nid(j), confidence=float(conf),
                        reason=f'録音の手がかり 楽譜の音高 {e_score:.2f} / 弾いた音高 {e_play:.2f}',
                        suggestion=dict(action='set_pitch', label='楽譜の音高にする', pitch=int(sp)))
        else:   # rhythm
            j = int(d['row'])
            item.update(key='rhythm:' + d['ids'][0], time=float(sk[j, 0]), note_id=nid(j), confidence=None,
                        reason='演奏の表現として扱う(提案なし)', suggestion=None)
        out_diffs.append(item)

    mt = []
    for m in measures:
        b0, b1 = m['start'] / tpqn, (m['start'] + m['length']) / tpqn
        mt.append(dict(n=m['number'], t0=beat_to_time(b0), t1=beat_to_time(b1)))
    perf_xml = notation.build_performance_score(xml_path, place, measures, tpqn)
    orig_xml = musicxml.colored(xml_path, {i: notation.COLORS[k] for i, k in orig_kind.items()}, ids=True)
    links = [dict(s=r['note_id'], n=nid(int(r['id'])), err=int(r['err'] == 1))
             for r in rows if r['note_id'] in score]
    return dict(diffs=out_diffs, measures=mt, links=links, original_xml=orig_xml, performance_xml=perf_xml,
                labels=notation.LABELS, colors=notation.COLORS)


# 1段の楽譜(波形の上の帯)の描画。Verovio の横の間隔(spacingLinear)を、楽譜の幅が
# 「1秒あたり段の高さの STRIP_RATIO 倍」に近くなるように選ぶ。画面では段の高さを 110px、時間を 120px/秒で
# 表示するので、既定の拡大率で楽譜と録音の時間の幅がおおよそ揃う(曲の音の密度によらない。app.js の STRIP_RATIO と同じ)
STRIP_RATIO = 120 / 110
STRIP_OPTIONS = {'breaks': 'none', 'scale': 35, 'footer': 'none', 'header': 'none', 'svgViewBox': True,
                 'svgAdditionalAttribute': ['measure@n'], 'adjustPageHeight': True, 'adjustPageWidth': True,
                 'spacingNonLinear': 0.6, 'mnumInterval': 1}   # 小節番号は毎小節(送ると段の始めが見えないので)


_strip_spacing = {}   # (楽譜の識別, 長さ) -> 選んだ spacingLinear(照合のたびに探し直さない)


def render_strip(xml, seconds, key=None):
    """改行なしの1段の SVG。seconds は楽譜全体の演奏の長さ(秒)。key は楽譜の識別(同じなら間隔の選び方を使い回す)。
    注意: Verovio は最初に使ったスレッドでしか正しく動かないので、サーバーでは描画のスレッドから呼ぶこと"""
    import re
    import verovio
    tk = verovio.toolkit()

    def render(lin):
        # 間隔の設定は読み込みのときに効く(redoLayout では変わらない)ので、そのたびに読み込む
        tk.setOptions(dict(STRIP_OPTIONS, spacingLinear=lin))
        if not tk.loadData(xml):
            raise ValueError('楽譜の描画に失敗しました: ' + tk.getLog()[-300:])
        svg = tk.renderToSVG(1)
        w, h = map(float, re.search(r'viewBox="0 0 (\S+) (\S+)"', svg).groups())
        return svg, w, h

    ck = (key, round(seconds))
    if ck in _strip_spacing:
        return render(_strip_spacing[ck])[0]
    best = (float('inf'), 0.25)
    if seconds > 0:
        lo, hi = 0.05, 1.0   # spacingLinear の範囲(Verovio の上限は 1)
        for _ in range(7):   # 幅は spacingLinear に対しておおむね増えるので二分法で探す
            mid = (lo + hi) / 2
            _, w, h = render(mid)
            best = min(best, (abs(w - seconds * h * STRIP_RATIO), mid))
            if w < seconds * h * STRIP_RATIO:
                lo = mid
            else:
                hi = mid
    _strip_spacing[ck] = best[1]
    return render(best[1])[0]
