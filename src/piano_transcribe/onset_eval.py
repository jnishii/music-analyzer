"""発音時刻の確認の記録(project.json の onset_checks)の整え方と、手法ごとの候補の評価(numpy だけ)

記録は音符の id ごとの dict(画面 annotator の「発音時刻の確認」で作り、保存のときにサーバーが normalize_checks で整える):
  before        確認の前の発音時刻(秒。欄で初めて見たとき)
  after         確認の後の発音時刻(= 保存したときの音符の発音時刻)
  candidates    手法ごとの候補時刻 {model, kong_peak, partial_flux, broadband_flux}(秒 or None。onset_check.METHODS)
  info          候補を計算したときの付帯情報(search(探した範囲 ±秒)、others、kong_height など。onset_check.candidates)
  unclear       「判定できない」の印(評価から除く)
  how           確認の方法(ok / click / arrow / candidate:<手法> / before / unclear)
  checked_at    確認した日時
  pitch, vel    保存したときのその音の音高・ベロシティ(サーバーが補う)
  audio_sha1    録音の識別(source.json の SHA-1。サーバーが補う)
  moved_after_check  確認の後にピアノロールで発音時刻が動いた(ドラッグ・矢印・再調整など)。
                     このときの after は今の時刻で、人が欄で確かめた時刻は checked_after に残す。評価からは除く

確認の後に動いた音の扱い(「確認を外す」ではなくこの形にした理由): 動かした後の時刻は人が録音で確かめたものではないので
評価には使えないが、記録を消すと、確認した事実と確認前の時刻・候補が失われ、動かした件数も数えられない。
after を今の時刻にそろえておけば、after は常に保存した MIDI と一致し(読む側が音符と突き合わせなくてよい)、
評価は moved_after_check の付かない記録だけを使えばよい。欄で確認し直すと、印のない新しい記録になる。
"""
import numpy as np

# 評価する手法(model は候補を計算したときの音符の時刻。採譜のままの時刻の誤差の目安)
EVAL_METHODS = ['model', 'kong_peak', 'partial_flux', 'broadband_flux']
MOVE_TOL = 0.0005  # 確認の後の時刻とこれより違えば「確認の後に動いた」(画面は 0.1ms に丸める)
NEAR_SEC = 0.010   # 「±10ms 以内」の幅
VEL_EDGES = (48, 80)  # ベロシティの段階の境(弱 <48、中 48〜79、強 ≥80)


def normalize_checks(checks, notes, audio_sha1=None, tol=MOVE_TOL):
    """保存のときに onset_checks を整える。notes にない id の確認は落とす。
    checks: {id: 記録}(古い形の [{id, ...}] も受ける)。戻り値: {id: 記録}(新しい dict。元は変えない)"""
    if isinstance(checks, list):
        checks = {c.get('id'): c for c in checks if isinstance(c, dict) and c.get('id') is not None}
    by_id = {n['id']: n for n in notes}
    res = {}
    for k, c in (checks or {}).items():
        n = by_id.get(k)
        if n is None or not isinstance(c, dict):
            continue
        r = {kk: v for kk, v in c.items() if kk != 'id'}
        on = float(n['on'])
        verified = r.get('checked_after', r.get('after'))
        if verified is not None and abs(on - float(verified)) > tol:
            r.update(after=on, checked_after=float(verified), moved_after_check=True)
        else:  # 確認したときの時刻のまま(動かした後に戻したときも)
            r.pop('checked_after', None)
            r.pop('moved_after_check', None)
            r['after'] = on if verified is None else float(verified)
        r['pitch'] = int(n['pitch'])
        if n.get('vel') is not None:
            r['vel'] = int(round(float(n['vel'])))
        if audio_sha1 and not r.get('audio_sha1'):
            r['audio_sha1'] = audio_sha1
        res[k] = r
    return res


def usable(rec):
    """評価に使える記録か(判定できない・確認の後に動いた・確認後の時刻がないものを除く)"""
    return (isinstance(rec, dict) and not rec.get('unclear') and not rec.get('moved_after_check')
            and rec.get('after') is not None)


def vel_band(vel, edges=VEL_EDGES):
    """ベロシティの段階の名前(None なら '不明')"""
    if vel is None:
        return '不明'
    lo, hi = edges
    v = float(vel)
    return f'弱(<{lo})' if v < lo else f'中({lo}〜{hi - 1})' if v < hi else f'強(≥{hi})'


def method_diffs(records, method):
    """使える記録の (候補 − 人の時刻) の秒の配列と、候補なしの件数"""
    d, missing = [], 0
    for r in records:
        t = (r.get('candidates') or {}).get(method)
        if t is None:
            missing += 1
        else:
            d.append(float(t) - float(r['after']))
    return np.array(d, float), missing


def summarize(diffs, missing, near=NEAR_SEC):
    """差(秒)の要約。ms の値で返す。
    bias_ms: 差の中央値(一定のずれ。負なら候補が人の時刻より早い)、early: 候補が早い割合、
    abs_median_ms / abs_p90_ms / within: |差| の中央値・90%点・±near 以内の割合(候補のあるものの中で)、
    resid_*: 一定のずれ(中央値)を引いた後の同じ値(ばらつき)、missing: 候補なしの割合"""
    n = len(diffs)
    total = n + missing
    res = dict(n=total, n_cand=n, missing=(missing / total) if total else None)
    if n == 0:
        res.update(bias_ms=None, early=None, abs_median_ms=None, abs_p90_ms=None, within=None,
                   resid_median_ms=None, resid_p90_ms=None, resid_within=None)
        return res
    bias = float(np.median(diffs))
    a, r = np.abs(diffs), np.abs(diffs - bias)
    res.update(bias_ms=bias * 1000, early=float(np.mean(diffs < 0)),
               abs_median_ms=float(np.median(a)) * 1000, abs_p90_ms=float(np.percentile(a, 90)) * 1000,
               within=float(np.mean(a <= near + 1e-9)),
               resid_median_ms=float(np.median(r)) * 1000, resid_p90_ms=float(np.percentile(r, 90)) * 1000,
               resid_within=float(np.mean(r <= near + 1e-9)))
    return res


def meta_summary(checks):
    """meta.json の onset_eval: 確認の件数と、手法ごとの人の時刻との差の中央値(ms、符号つき)と |差| の中央値"""
    recs = list((checks or {}).values()) if isinstance(checks, dict) else list(checks or [])
    use = [r for r in recs if usable(r)]
    methods = {}
    for m in EVAL_METHODS:
        d, missing = method_diffs(use, m)
        s = summarize(d, missing)
        methods[m] = dict(n=s['n_cand'], missing=missing,
                          median_ms=None if s['bias_ms'] is None else round(s['bias_ms'], 2),
                          abs_median_ms=None if s['abs_median_ms'] is None else round(s['abs_median_ms'], 2))
    return dict(checks=len(recs), unclear=sum(1 for r in recs if isinstance(r, dict) and r.get('unclear')),
                moved_after_check=sum(1 for r in recs if isinstance(r, dict) and r.get('moved_after_check')
                                      and not r.get('unclear')),
                used=len(use), methods=methods)
