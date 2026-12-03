"""次の作業の候補への印と質問(開発管理アプリ。T46)

残す先は docs/development/triage.json(git で管理する。人と Claude が読む)。形は docs/development/overview.md の 4.4 が正本:

    {
      "about": "…(このファイルの説明)",
      "items": {
        "<候補の ID>": {
          "mark": "採用" | "保留" | "やめる" | null,   印(画面で付ける・取り消す)
          "reason": "…",                                 一言の理由(画面)
          "marked_at": "2026-12-03T10:00:00+09:00",      印を付けた日時(画面)
          "task": "T47" | null,                          採用した候補をタスクにしたときの工程表の ID(Claude が書く)
          "snapshot": {"kind", "apps", "text", "source", "path"},  候補の本文の写し(画面で書くたびに今の候補で更新)
          "questions": [{"id": "q1", "text": "…", "asked_at": "…",   質問(画面で足す・取り消す)
                         "answer": "…" | null, "answered_at": "…" | null}]   答え(Claude が書く)
        }
      }
    }

書き込みの約束(music_io/files.py): 読み込んだ後に別の所(Claude など)で書かれていれば files.FileExists(サーバーは 409)。
画面で「最新に当てる」を選ぶと overwrite=True で、最新のファイルにこの操作だけを当てる(人や Claude の書いた分は消えない)。
書くたびに 1 世代前を triage.json.bak に残す。キーの順は固定、字下げ 2、ensure_ascii=False
"""
import datetime
import json
import os

from music_io import files

PATH = 'docs/development/triage.json'
MARKS = ['採用', '保留', 'やめる']
ABOUT = ('次の作業の候補への印(採用・保留・やめる)と質問。開発管理アプリ(make dev)の「2. 次の作業を選ぶ」で書く。'
         'Claude は作業の始めにこのファイルを読み、答えのない質問に answer と answered_at を書き、採用した候補を工程表のタスクにしたら task に ID を書く。'
         '形は docs/development/overview.md の 4.4')
ITEM_KEYS = ['mark', 'reason', 'marked_at', 'task', 'snapshot', 'questions']
SNAP_KEYS = ['kind', 'apps', 'text', 'source', 'path']
Q_KEYS = ['id', 'text', 'asked_at', 'answer', 'answered_at']
MAX_REASON, MAX_QUESTION = 300, 2000


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec='seconds')


def empty():
    return {'about': ABOUT, 'items': {}}


def load(path):
    """(中身, 更新時刻)。ファイルがなければ (空の形, None)。読めなければ ValueError"""
    if not os.path.exists(path):
        return empty(), None
    mtime = os.path.getmtime(path)
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
    except ValueError as e:
        raise ValueError(f'{PATH} が JSON として読めません({e})。ファイルを直してください') from None
    if not isinstance(data, dict) or not isinstance(data.get('items', {}), dict):
        raise ValueError(f'{PATH} の形が違います(items が候補の ID ごとの辞書でない)')
    data.setdefault('items', {})
    return data, mtime


def _ordered(d, keys):
    """決まったキーを決まった順に、知らないキー(Claude が足したものなど)は後ろに名前の順で残す"""
    out = {k: d.get(k) for k in keys}
    for k in sorted(set(d) - set(keys)):
        out[k] = d[k]
    return out


def normalize(data):
    """書き出す形(キーの順を固定。候補は ID の順)"""
    items = {}
    for cid in sorted(data.get('items', {})):
        e = dict(data['items'][cid])
        e['snapshot'] = _ordered(e.get('snapshot') or {}, SNAP_KEYS)
        e['questions'] = [_ordered(q, Q_KEYS) for q in (e.get('questions') or [])]
        items[cid] = _ordered(e, ITEM_KEYS)
    top = {'about': data.get('about') or ABOUT, 'items': items}
    for k in sorted(set(data) - {'about', 'items'}):
        top[k] = data[k]
    return top


def dumps(data):
    return json.dumps(normalize(data), ensure_ascii=False, indent=2) + '\n'


def snapshot(c):
    """候補(dashboard.candidates の 1 行)の本文の写し"""
    return {'kind': c['kind'], 'apps': list(c['apps']), 'text': c['text'], 'source': c['source'].get('label', ''),
            'path': c['source'].get('path', '')}


def _empty_entry(e):
    return not e.get('mark') and not e.get('questions') and not e.get('task')


def apply(data, body, candidate):
    """画面の操作を中身に当てる(data を直す)。candidate は今の候補(元の候補が見つからなければ None)
    body: {op: mark | ask | unask, id, mark(null で取り消し), reason, text, qid}"""
    cid = str(body.get('id') or '').strip()
    if not cid:
        raise ValueError('候補の ID がありません')
    items = data.setdefault('items', {})
    if candidate is None and cid not in items:
        raise KeyError(f'候補がありません: {cid}')
    op = body.get('op')
    e = items.get(cid) or {'mark': None, 'reason': '', 'marked_at': None, 'task': None, 'snapshot': {}, 'questions': []}
    if op == 'mark':
        mark = body.get('mark') or None
        if mark is not None and mark not in MARKS:
            raise ValueError(f'印は {"・".join(MARKS)} のどれか: {mark}')
        reason = str(body.get('reason') or '').strip()
        if len(reason) > MAX_REASON:
            raise ValueError(f'理由が長すぎます({MAX_REASON} 文字まで)')
        if mark is None:   # 取り消し(理由も消す)
            e.update(mark=None, reason='', marked_at=None)
        else:
            if mark != e.get('mark'):
                e['marked_at'] = now()
            e.update(mark=mark, reason=reason)
    elif op == 'ask':
        text = str(body.get('text') or '').strip()
        if not text:
            raise ValueError('質問が空です')
        if len(text) > MAX_QUESTION:
            raise ValueError(f'質問が長すぎます({MAX_QUESTION} 文字まで)')
        qs = e.setdefault('questions', [])
        n = max([int(q['id'][1:]) for q in qs if str(q.get('id', '')).startswith('q') and str(q['id'][1:]).isdigit()] + [0])
        qs.append({'id': f'q{n + 1}', 'text': text, 'asked_at': now(), 'answer': None, 'answered_at': None})
    elif op == 'unask':
        qid = body.get('qid')
        qs = e.get('questions') or []
        q = next((q for q in qs if q.get('id') == qid), None)
        if q is None:
            raise KeyError(f'質問がありません: {qid}')
        if q.get('answer'):
            raise ValueError('答えのある質問は取り消せません(答えの記録を残すため)')
        e['questions'] = [x for x in qs if x is not q]
    else:
        raise ValueError(f'操作が違います: {op}')
    if candidate is not None:
        e['snapshot'] = snapshot(candidate)
    if _empty_entry(e):
        items.pop(cid, None)
    else:
        items[cid] = e
    return data


def save(path, body, candidate):
    """操作を当てて書く。返すのは書いた後の (中身, 更新時刻)。
    body の base_mtime(画面が読み込んだときの更新時刻。ファイルがなければ null)が今と違えば files.FileExists。
    overwrite なら最新のファイルにこの操作を当てる"""
    data, mtime = load(path)
    if not body.get('overwrite'):
        base = body.get('base_mtime')
        same = (mtime is None and base is None) or (mtime is not None and base is not None and abs(float(base) - mtime) <= 1e-6)
        if not same:
            raise files.FileExists(path, f'{PATH} が、読み込んだ後に別の所で書かれています(Claude が答えを書いたなど)。'
                                   '最新のファイルにこの変更を当てますか(前のものは .bak に残します)', suggestion=None)
    apply(data, body, candidate)
    files.backup(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    files.write_text(path, dumps(data), overwrite=True)
    return load(path)


def summary(data, current_ids):
    """全体の画面の数: 答えを待つ質問・採用したがタスクになっていない・元の候補が見つからない、と印ごとの数"""
    items = data.get('items', {})
    marks = {m: sum(1 for e in items.values() if e.get('mark') == m) for m in MARKS}
    return dict(waiting=sum(1 for e in items.values() for q in e.get('questions') or [] if not q.get('answer')),
                answered=sum(1 for e in items.values() for q in e.get('questions') or [] if q.get('answer')),
                adopted_no_task=sum(1 for e in items.values() if e.get('mark') == '採用' and not e.get('task')),
                orphans=sum(1 for cid in items if cid not in current_ids), marks=marks)
