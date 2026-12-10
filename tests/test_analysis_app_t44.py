"""楽曲分析アプリの手法のタブとリズムのタブ(T44)のサーバーの API の検査

手法の一覧・作る(別のスレッドの処理と進み具合)・人が直した結果の確かめ(409・飛ばす・.bak)・作れない手法の理由・消す・
全楽譜の注釈との一致(評価の関数を渡したときだけ)・リズムの値"""
import http.client
import json
import os
import time

from score_analysis import harmony, methods
from test_analysis_app import env, make  # noqa: F401(fixture)


def post(client, path, body):
    c = http.client.HTTPConnection('127.0.0.1', client.port, timeout=30)
    c.request('POST', path, body=json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
    r = c.getresponse()
    out = json.loads(r.read())
    c.close()
    return r.status, out


def wait(client, job):
    for _ in range(600):
        st, j = client.api('/api/job', id=job['id'])
        assert st == 200
        if j['state'] != 'running':
            return j
        time.sleep(0.02)
    raise AssertionError('処理が終わりません')


def test_一覧と作る(make, env):
    cl = make()
    st, r = cl.api('/api/methods', score='pedb:piece-o-p1')
    assert st == 200 and [m['name'] for m in r['methods']][:3] == ['auto', 'auto-phrase-cadence', 'lbdm']
    assert r['n_scores'] == 1 and not r['accuracy']   # 同じファイル名の 2 つの楽譜は 1 つ
    ha = next(m for m in r['methods'] if m['name'] == 'ha_direct')
    assert not ha['runnable'] and '重みを使わない' in ha['reason']
    st, job = post(cl, '/api/methods/run', dict(score='pedb:piece-o-p1', method='auto', scope='score'))
    assert st == 200 and job['state'] == 'running'
    j = wait(cl, job)
    assert j['state'] == 'done' and j['result']['written'] == 1 and '書いた 1' in j['message']
    path = os.path.join(env['analysis'], 'methods', 'auto', 'piece.harmony.tsv')
    assert os.path.exists(path)
    st, r = cl.api('/api/methods', score='pedb:piece-o-p1')
    auto = next(m for m in r['methods'] if m['name'] == 'auto')
    assert (auto['have'], auto['current'], auto['estimates']) == (1, 'auto', list(methods.ESTIMATES)) and auto['created_text']
    st, a = cl.api('/api/analysis', score='pedb:piece-o-p1')
    assert 'method:auto' in [s['id'] for s in a['sources']]   # 作った結果が推定に出る
    # 全楽譜(PEDB の 2 つのフォルダの同じ楽譜は 1 つ)
    st, job = post(cl, '/api/methods/run', dict(method='lbdm', scope='all'))
    j = wait(cl, job)
    assert j['state'] == 'done' and j['result']['n'] == 1 and j['result']['written'] == 1


def test_人が直した結果は確かめる(make, env):
    cl = make()
    wait(cl, post(cl, '/api/methods/run', dict(score='pedb:piece-o-p1', method='auto'))[1])
    path = os.path.join(env['analysis'], 'methods', 'auto', 'piece.harmony.tsv')
    with open(path, 'a') as f:
        f.write('x\n')
    st, r = post(cl, '/api/methods/run', dict(score='pedb:piece-o-p1', method='auto'))
    assert st == 409 and r['edited'] == [path] and r['kind'] == 'run'
    j = wait(cl, post(cl, '/api/methods/run', dict(score='pedb:piece-o-p1', method='auto', skip_edited=True))[1])
    assert j['result']['edited'] == 1 and open(path).read().endswith('x\n')
    j = wait(cl, post(cl, '/api/methods/run', dict(score='pedb:piece-o-p1', method='auto', overwrite=True))[1])
    assert j['result']['written'] == 1 and open(path + '.bak').read().endswith('x\n') and not harmony.is_edited(path)
    # 消す: 人が直したものは確かめる
    with open(path, 'a') as f:
        f.write('y\n')
    st, r = post(cl, '/api/methods/delete', dict(score='pedb:piece-o-p1', method='auto'))
    assert st == 409 and r['kind'] == 'delete' and os.path.exists(path)
    st, r = post(cl, '/api/methods/delete', dict(score='pedb:piece-o-p1', method='auto', confirm=True))
    assert st == 200 and r['deleted'] == 1 and not os.path.exists(path) and open(path + '.bak').read().endswith('y\n')


def test_作れない手法と不正な名前(make, env):
    cl = make()
    st, r = post(cl, '/api/methods/run', dict(score='pedb:piece-o-p1', method='ha_rule_e'))
    assert st == 400 and '--result' in r['error']
    st, r = post(cl, '/api/methods/run', dict(score='pedb:piece-o-p1', method='../x'))
    assert st == 400 and '不正' in r['error']
    st, r = post(cl, '/api/methods/run', dict(score='pedb:piece-o-p1', ha=dict(unit='half', how='vote', single='none')))
    assert st == 400 and 'ha_direct-half-vote' in r['error']   # 重みを使わない設定
    st, r = post(cl, '/api/methods/accuracy', {})
    assert st == 400 and 'compare_methods' in r['error']


def test_注釈との一致は評価の関数で(make, env, monkeypatch):
    from score_analysis import expert
    monkeypatch.setattr(expert, 'find', lambda xml, root=None: dict(piece='piece', path='x', rel='x', title='曲', barmap=None, bars=None))
    seen = []

    def summarize(entries, names):
        seen.append((len(entries), names, [it['id'] for e in entries for it in e['items']]))
        return dict(head=['調'], pieces=[], rows=[])
    cl = make(summarize=summarize)
    wait(cl, post(cl, '/api/methods/run', dict(score='pedb:piece-o-p1', method='lbdm'))[1])
    st, r = cl.api('/api/methods', score='pedb:piece-o-p1')
    assert r['accuracy']
    j = wait(cl, post(cl, '/api/methods/accuracy', {})[1])
    assert j['state'] == 'done' and seen == [(1, ['lbdm'], ['method:lbdm'])] and j['result']['head'] == ['調']


def test_リズム(make, env):
    st, r = make().api('/api/rhythm', score='pedb:piece-o-p1')
    assert st == 200 and r['onsets'] and r['grid'] and r['stats']['n_notes'] > 0
    o = r['onsets'][0]
    assert o['q'] == 0 and o['level'] == 'bar' and o['w'] == 7 and set(r['notes'][o['ids'][0]][:2]) <= set(range(8))
    st, r = make().api('/api/rhythm', score='')
    assert st == 400
