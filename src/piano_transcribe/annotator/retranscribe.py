"""採譜し直したときの、修正の引き継ぎ(サーバーから切り出した純粋な関数)

採譜し直す(しきい値やデバイスを変える)と、model.npz の notes・cand の行が変わる。音符の id
(モデルの音 m<行>、見落としの候補 c<行>)は行番号なので、そのままでは意味が変わってしまう。
merge は、保存してある修正(project.json)を新しい結果に引き継ぐ。

「修正を残す」の意味
  - 残す音(人の手が入った音)は、時刻・音高・ベロシティ・印(edited, refined, weak ...)をそのまま残す
      人が足した音(u<番号>)、楽譜の提案で足した音(s<番号>)、受け入れた候補(c<番号>)、
      修正したモデルの音(m<番号>。下の is_modified)
  - モデルの出力のままの音は捨てて、新しい結果の音に入れ替える
  - 修正したモデルの音とは(edits.py の数え方に揃える): 発音が MOVE_TOL より動いた、長さが LENGTH_TOL
    より変わった、音高が違う、のどれか。加えて、edits.py が数えないベロシティの変更と、画面が付ける印
    (edited: 画面で動かした・ベロシティを変えた、refined: 再調整した)、T10 の発音時刻の確認(onset_checks)の
    ある音も、人が確かめた音として残す

id の付け直し(新しいモデルの音の id とぶつからないようにする)
  残す音それぞれに「元の位置」を決める。修正したモデルの音・受け入れた候補は、元のモデルの出力の行
  (前の model.npz の音高と発音。人が直す前の位置)、人が足した音・楽譜の提案の音は今の位置。
  1. 元の位置(なければ今の位置)の近く(同じ音高、発音 ±MATCH_TOL)に新しいモデルの音があれば、その音と
     対応するとみなし、id を m<新しい行> にする(新しいモデルの音は、人の版に置き換わる。src は 'model')。
     人の版が新しいモデルの音と同じ(差が許容内)なら、ただのモデルの音に戻す(修正の印を外す)
  2. なければ、新しい見落としの候補の近くにあるか探し、あれば c<新しい行>(受け入れた候補。src は 'cand')
  3. どちらにもなければ、u・s の音は id をそのまま、m・c の音は新しい u<番号>(src は 'user')にする
     (新しい結果ではモデルが出さない音を、人が残している)
  id を変えた音には prev_id(前の id)を付ける

削除・却下の引き継ぎ
  - 削除したモデルの音(deleted): 同じ音高で発音 ±MATCH_TOL の新しいモデルの音があれば、それも削除する
    (deleted の id と値は新しい音のものにする)。新しい候補にあれば、候補からも除く。どちらにもなければ記録を捨てる
  - 却下した候補(前の cand にあって、保存した音にも未確認の候補にもないもの): 新しい結果でモデルの音に
    なっていれば削除する(deleted に rejected_candidate: true で入れる)。新しい候補にあれば候補から除く
  - 対応を探す順は、残す音(元の位置、今の位置)、削除、却下。新しい音1つは1回しか使わない

判定と確認
  - judgments(違いごとの判定)のうち、キーが楽譜の音の id のもの(missing: pitch: rhythm:)はそのまま。
    extra:<音符の id> は、その音の新しい id に付け直す。モデルのままで入れ替えた音も、同じ音高・近い発音の
    新しいモデルの音に対応させて付け直す。対応がなければ捨てる
  - onset_checks(T10)も同じく、音符の id を付け直す(確認した音は残す音なので、ふつうは必ず対応がある)
  - diffs(保存したときの違いの一覧)は古くなるので捨てる(次の照合で出し直す)

ペダル: 保存したペダルがモデルの出力のままなら新しい結果に、人が変えていればそのまま残す。

出発点の MIDI があるプロジェクト(start.py)では、音符のもと(i<番号>)は MIDI で、採譜し直しても変わらない。
変わるのは候補(MIDI にないモデルの音 m<行>・見落としの候補 c<行>)だけなので、merge_start を使う
  - 音符・削除・ペダル・ほかの判定はそのまま残す。モデルの音を音符に足すことはしない(新しく見つかった音は候補に出す)
  - 受け入れた候補は、同じ音高・近い発音の新しい候補の id に付け直す。なければ u<番号>(人が残した音)にする
  - 却下した候補・消した音・人が足した音に当たる新しい候補は出さない
"""
import numpy as np

from .edits import LENGTH_TOL, MOVE_TOL, _index

MATCH_TOL = 0.05   # 前後の結果の音を同じ音とみなす発音の差(秒)。server._new_candidates と同じ
PEDAL_TOL = 0.001
# merge が作り直す項目(それ以外の project.json の項目はそのまま残す)
MERGED_KEYS = ('notes', 'candidates', 'deleted', 'pedal', 'judgments', 'onset_checks', 'diffs', 'saved_at')


def _arr(a, cols=4):
    return np.asarray(a if a is not None else [], float).reshape(-1, cols)


def model_note(row, i, pre='m', src='model'):
    """model.npz の行を、画面の音符の形(server.Store.load と同じ)にする"""
    return dict(id=f'{pre}{i}', on=float(row[0]), off=float(row[1]), pitch=int(row[2]), vel=int(round(row[3])), src=src)


def _same(n, row):
    """音符 n がモデルの行 row と同じか(edits.py の許容に揃える。ベロシティは丸めた値で比べる)"""
    on, off, p, v = float(row[0]), float(row[1]), int(row[2]), int(round(row[3]))
    return (abs(n['on'] - on) <= MOVE_TOL and abs((n['off'] - n['on']) - (off - on)) <= LENGTH_TOL
            and int(n['pitch']) == p and int(round(n.get('vel', v))) == v)


def _checked_ids(onset_checks):
    if isinstance(onset_checks, dict):
        return set(onset_checks)
    return {c.get('id') for c in onset_checks or [] if isinstance(c, dict)}


def is_modified(n, model_notes, checked=()):
    """モデルの音(id が m<行>)に人の手が入っているか。m 以外の音は常に True(人が足した・受け入れた音)"""
    k = _index(n['id'], 'm')
    if k is None or k >= len(model_notes):
        return True
    return bool(n.get('edited') or n.get('refined') or n['id'] in checked or not _same(n, model_notes[k]))


class _Pool:
    """新しい結果の音(行の配列)のうち、まだ使っていないものから、同じ音高・近い発音の行を探す"""

    def __init__(self, rows):
        self.rows = rows
        self.used = set()

    def find(self, pitch, on, tol=MATCH_TOL):
        if not len(self.rows):
            return None
        d = np.abs(self.rows[:, 0] - on)
        ok = (self.rows[:, 2] == pitch) & (d <= tol)
        for j in np.argsort(d):
            if ok[j] and int(j) not in self.used:
                return int(j)
        return None

    def take(self, pitch, on):
        j = self.find(pitch, on)
        if j is not None:
            self.used.add(j)
        return j


def _rejected(saved, old_cand):
    """却下した候補の行番号(前の cand のうち、保存した音にも未確認の候補にもないもの)"""
    ids = {n['id'] for n in saved.get('notes', [])} | {c['id'] for c in saved.get('candidates', [])}
    return [i for i in range(len(old_cand)) if f'c{i}' not in ids]


def summarize(saved, old_model):
    """保存してある修正の件数(採譜し直す前の確認に出す)。saved は project.json(なければ None)"""
    old_notes, old_cand = _arr(old_model['notes']), _arr(old_model['cand'])
    if not saved:
        return dict(has_edits=False, user=0, modified=0, accepted=0, deleted=0, rejected=0, judgments=0,
                    onset_checks=0, pedal_edited=False)
    checked = _checked_ids(saved.get('onset_checks'))
    notes = saved.get('notes', [])
    kinds = [n['id'][:1] for n in notes if is_modified(n, old_notes, checked)]
    res = dict(user=sum(1 for k in kinds if k not in 'mc'), modified=kinds.count('m'), accepted=kinds.count('c'),
               deleted=len(saved.get('deleted', [])), rejected=len(_rejected(saved, old_cand)),
               judgments=len(saved.get('judgments') or {}), onset_checks=len(checked),
               pedal_edited=not _same_pedal(saved.get('pedal'), old_model.get('pedal')))
    res['has_edits'] = bool(res['user'] or res['modified'] or res['accepted'] or res['deleted'] or res['rejected']
                            or res['judgments'] or res['onset_checks'] or res['pedal_edited'])
    return res


def _same_pedal(a, b):
    a, b = _arr(a, 2), _arr(b, 2)
    return a.shape == b.shape and (not len(a) or float(np.max(np.abs(a - b))) <= PEDAL_TOL)


def summarize_start(saved, base_notes, base_pedal, offered):
    """summarize の、出発点の MIDI があるときの版。base_notes・base_pedal は出発点(ずれの補正の後)、
    offered は示した候補 [(id, 行)](start.candidates)"""
    # モデルの出力の代わりに出発点と比べる。i<番号> を m<番号> と読み替えれば規則は同じ。示した候補は c<番号> にする
    to = {i: f'c{k}' for k, (i, _) in enumerate(offered)}

    def rename(i):
        k = _index(i, 'i')
        return f'm{k}' if k is not None else to.get(i, 'u:' + str(i))
    if saved:
        one = lambda n: dict(n, id=rename(n['id'])) if isinstance(n, dict) and 'id' in n else n
        oc = saved.get('onset_checks')
        oc = {rename(k): v for k, v in oc.items()} if isinstance(oc, dict) else [one(c) for c in oc or []]
        saved = dict(saved, onset_checks=oc, **{k: [one(n) for n in saved.get(k) or []]
                                               for k in ('notes', 'candidates', 'deleted')})
    return summarize(saved, dict(notes=base_notes, cand=[r for _, r in offered], pedal=base_pedal))


def fresh_start(base_notes, base_pedal, offered):
    """修正を捨てたときの project.json の中身(出発点の MIDI のまま)"""
    res = fresh(dict(notes=[], cand=[], pedal=base_pedal))
    res.update(notes=[model_note(r, i, 'i', 'start') for i, r in enumerate(_arr(base_notes))],
               candidates=[dict(model_note(r, 0, src='cand'), id=i) for i, r in offered])
    return res


def merge_start(saved, old_offered, new_offered):
    """merge の、出発点の MIDI があるときの版。old_offered・new_offered: 前と新しい候補 [(id, 行)](start.candidates)。
    戻り値は merge と同じ形。規則はこのファイルの先頭を参照"""
    saved = dict(saved)
    old = dict(old_offered)
    pool = _Pool(_arr([r for _, r in new_offered]))
    notes, deleted = saved.get('notes', []), saved.get('deleted', [])
    count = dict(base='start', kept=len(notes), kept_accepted=0, renamed=0, rejected_carried=0)
    next_u = 1 + max([_index(n['id'], 'u') or 0 for n in notes] + [0])
    idmap = {}

    def take(n):
        """n(元の候補の位置、なければ今の位置)に当たる新しい候補の id"""
        at = [(int(old[n['id']][2]), float(old[n['id']][0]))] if n['id'] in old else []
        for p, t in at + [(int(n['pitch']), float(n['on']))]:
            j = pool.take(p, t)
            if j is not None:
                return new_offered[j][0]
        return None

    def carry(n, keep):
        nonlocal next_u
        if n['id'][:1] not in 'mc':
            if n['id'][:1] != 'i':   # 人が足した音: 同じ音を候補に出さない
                take(n)
            idmap[n['id']] = n['id']
            return n
        new = take(n)
        if keep:
            count['kept_accepted'] += 1
            if new is None:
                new, next_u = f'u{next_u}', next_u + 1
        if new is None:
            return None
        idmap[n['id']] = new
        if new == n['id']:
            return n
        count['renamed'] += 1
        return dict(n, id=new, prev_id=n['id'], src='user' if new[0] == 'u' else 'cand')

    # 候補から来た音を先に対応させる(近くの人が足した音に取られないように)。並びは元のまま
    order = sorted(range(len(notes)), key=lambda k: notes[k]['id'][:1] not in 'mc')
    done = {k: carry(notes[k], True) for k in order}
    out_notes = [done[k] for k in range(len(notes))]
    out_deleted = [d for d in (carry(d, False) for d in deleted) if d is not None]
    seen = {n['id'] for k in ('notes', 'candidates', 'deleted') for n in saved.get(k, [])}
    for i, r in old_offered:
        if i not in seen and pool.take(int(r[2]), float(r[0])) is not None:
            count['rejected_carried'] += 1
    for c in saved.get('candidates', []):   # 未確認の候補に付いた判定も、id を付け直す
        r = old.get(c['id'], (c['on'], 0, c['pitch']))
        j = pool.find(int(r[2]), float(r[0]))
        if j is not None:
            idmap.setdefault(c['id'], new_offered[j][0])
    judgments = {}
    for key, v in (saved.get('judgments') or {}).items():
        if key.startswith('extra:'):
            nid = idmap.get(key[len('extra:'):])
            if nid is None:
                continue
            key = 'extra:' + nid
        judgments[key] = v
    res = {k: v for k, v in saved.items() if k not in ('diffs', 'saved_at')}
    oc = saved.get('onset_checks')
    if isinstance(oc, dict):
        res['onset_checks'] = {idmap[k]: v for k, v in oc.items() if k in idmap}
    elif oc:
        res['onset_checks'] = [dict(c, id=idmap[c['id']]) for c in oc if isinstance(c, dict) and c.get('id') in idmap]
    candidates = [dict(model_note(r, 0, src='cand'), id=i) for k, (i, r) in enumerate(new_offered) if k not in pool.used]
    res.update(notes=out_notes, candidates=candidates, deleted=out_deleted, judgments=judgments)
    count.update(notes=len(out_notes), candidates=len(candidates))
    return res, count


def fresh(new_model):
    """修正を捨てたときの project.json の中身(新しい結果のまま)"""
    notes, cand = _arr(new_model['notes']), _arr(new_model['cand'])
    return dict(notes=[model_note(r, i) for i, r in enumerate(notes)],
                candidates=[model_note(r, i, 'c', 'cand') for i, r in enumerate(cand)],
                deleted=[], pedal=[[float(a), float(b)] for a, b in _arr(new_model['pedal'], 2)], judgments={})


def merge(saved, old_model, new_model):
    """保存してある修正(saved = project.json の中身)を、新しい採譜の結果に引き継ぐ。
    old_model, new_model: dict(notes, cand, pedal)(model.npz の配列。notes・cand の行は [発音, 離鍵, 音高, ベロシティ])
    戻り値: (新しい project.json の中身, 引き継ぎの件数 dict)。規則はこのファイルの先頭を参照"""
    old_notes, old_cand = _arr(old_model['notes']), _arr(old_model['cand'])
    new_notes, new_cand = _arr(new_model['notes']), _arr(new_model['cand'])
    models, cands = _Pool(new_notes), _Pool(new_cand)
    saved = dict(saved or {})
    checked = _checked_ids(saved.get('onset_checks'))
    idmap = {}   # 前の id -> 新しい id(判定・確認の付け直しに使う)
    count = dict(kept=0, kept_user=0, kept_modified=0, kept_accepted=0, renamed=0, merged_into_model=0,
                 became_plain=0, deleted_carried=0, deleted_dropped=0, rejected_carried=0,
                 replaced=0, judgments_dropped=0, onset_checks_dropped=0)

    kept, replaced = [], []
    for n in saved.get('notes', []):
        (kept if is_modified(n, old_notes, checked) else replaced).append(n)
    # 元のモデルの行に結びつく音(m・c)を先に、人が足した音をあとに対応させる
    kept.sort(key=lambda n: 0 if (_index(n['id'], 'm') is not None or _index(n['id'], 'c') is not None) else 1)

    def anchors(n):
        """対応を探す位置: 元のモデルの行(あれば)、今の位置"""
        out = []
        k, c = _index(n['id'], 'm'), _index(n['id'], 'c')
        if k is not None and k < len(old_notes):
            out.append((int(old_notes[k][2]), float(old_notes[k][0])))
        elif c is not None and c < len(old_cand):
            out.append((int(old_cand[c][2]), float(old_cand[c][0])))
        out.append((int(n['pitch']), float(n['on'])))
        return out

    used_ids = {n['id'] for n in kept}
    next_u = 1 + max([_index(i, 'u') or 0 for i in used_ids] + [0])
    out_notes = []
    for n in kept:
        kind = n['id'][:1]
        count['kept'] += 1
        count['kept_' + ('modified' if kind == 'm' else 'accepted' if kind == 'c' else 'user')] += 1
        m = dict(n)
        j = next((j for p, t in anchors(n) for j in [models.take(p, t)] if j is not None), None)
        if j is not None:
            if _same(n, new_notes[j]) and n['id'] not in checked and not n.get('refined'):
                m = model_note(new_notes[j], j)   # 人の版が新しい結果と同じなら、ただのモデルの音
                count['became_plain'] += 1
            else:
                m.update(id=f'm{j}', src='model', edited=True)
                count['merged_into_model'] += 1
        else:
            c = next((c for p, t in anchors(n) for c in [cands.take(p, t)] if c is not None), None)
            if c is not None:
                m.update(id=f'c{c}', src='cand', edited=True)
            elif kind in 'mc':
                m.update(id=f'u{next_u}', src='user', edited=True)
                next_u += 1
        if m['id'] != n['id']:
            m['prev_id'] = n['id']
            count['renamed'] += 1
        idmap[n['id']] = m['id']
        out_notes.append(m)

    deleted = []
    for d in saved.get('deleted', []):
        j = models.take(int(d['pitch']), float(d['on']))
        cands.take(int(d['pitch']), float(d['on']))   # 候補に出ていても、人が消した音なので出さない
        if j is None:
            count['deleted_dropped'] += 1
            continue
        nd = dict(d, **{k: v for k, v in model_note(new_notes[j], j).items() if k != 'src'})
        if nd['id'] != d['id']:
            nd['prev_id'] = d['id']
        idmap[d['id']] = nd['id']
        deleted.append(nd)
        count['deleted_carried'] += 1
    for i in _rejected(saved, old_cand):
        p, t = int(old_cand[i][2]), float(old_cand[i][0])
        j = models.take(p, t)
        if j is not None:   # 却下した候補が、新しい結果ではモデルの音になった
            deleted.append(dict({k: v for k, v in model_note(new_notes[j], j).items() if k != 'src'},
                                rejected_candidate=True, prev_id=f'c{i}'))
            count['rejected_carried'] += 1
        elif cands.take(p, t) is not None:
            count['rejected_carried'] += 1

    # モデルのままだった音は入れ替える。判定の付け直しのために、対応する新しい音を探す
    plain = _Pool(new_notes)
    plain.used = set(models.used)
    for n in replaced:
        k = _index(n['id'], 'm')
        j = plain.take(int(old_notes[k][2]), float(old_notes[k][0]))
        if j is not None:
            idmap[n['id']] = f'm{j}'
        count['replaced'] += 1
    for j in range(len(new_notes)):
        if j not in models.used:
            out_notes.append(model_note(new_notes[j], j))
    out_notes.sort(key=lambda n: (n['on'], n['pitch']))
    candidates = [model_note(new_cand[c], c, 'c', 'cand') for c in range(len(new_cand)) if c not in cands.used]

    judgments = {}
    for key, v in (saved.get('judgments') or {}).items():
        if key.startswith('extra:'):
            nid = idmap.get(key[len('extra:'):])
            if nid is None:
                count['judgments_dropped'] += 1
                continue
            key = 'extra:' + nid
        judgments[key] = v
    res = {k: v for k, v in saved.items() if k not in MERGED_KEYS}
    oc = saved.get('onset_checks')
    if isinstance(oc, dict):
        res['onset_checks'] = {}
        for k, v in oc.items():
            if k in idmap:
                res['onset_checks'][idmap[k]] = v
            else:
                count['onset_checks_dropped'] += 1
    elif oc:
        res['onset_checks'] = []
        for c in oc:
            if isinstance(c, dict) and c.get('id') in idmap:
                res['onset_checks'].append(dict(c, id=idmap[c['id']]))
            else:
                count['onset_checks_dropped'] += 1
    pedal = saved.get('pedal')
    if pedal is None or _same_pedal(pedal, old_model.get('pedal')):
        pedal = [[float(a), float(b)] for a, b in _arr(new_model['pedal'], 2)]
    res.update(notes=out_notes, candidates=candidates, deleted=deleted, pedal=pedal, judgments=judgments)
    count.update(notes=len(out_notes), candidates=len(candidates), new_model_notes=len(new_notes))
    return res, count
