"""観点の自動選択(IDyOM の viewpoint selection)を、候補の評価ごとに別の SBCL の起動で並べて行う(T58)

選び方は T49 で使った IDyOM 1.8 の山登り(前向き・後ろ向き。select.lisp)と同じ:
  - 候補は basis の観点と、その連結(max-links 個まで)。系は候補の並び。評価値は交差検証の曲ごとの平均の IC(小さいほど良い)
  - 今の系から、(1) 1 つ除いた系(系が 3 つ以上のとき)をすべて評価し、最良が今の系より良ければそちらへ進む。
    (2) 良くなければ、まだ使っていない候補を 1 つ足した系をすべて評価し、最良が今の系より良ければ進む。(3) どちらも良くならなければ止める
  - 予測する観点を含まない系(評価値なし)は、いつも最も悪いとして扱う。同じ値の系は、前向き・後ろ向きとも、並べた順の後ろにあるものが先に来る
    (IDyOM の探索がリストに push してから安定に並べ替えるのと同じ)
  - 同じ集合の系は、並びが違っても評価し直さない
並べるのは (1) と (2) の中の評価だけ(どの系を評価するかは前の結果で決まるので、段どうしは順に進む)。評価の値は 1 本ずつ動かしても同じになる
(確かめ方は docs/score_analysis/idyom.md の 4.2)。IDyOM のコードは写していない。探索の手順は Pearce (2005) の記述による。
"""
import concurrent.futures as cf
import os
import time

DEFAULT_WORKER_HEAP_MB = 3072     # 並べる 1 本の SBCL のヒープ(単旋律の評価の実際の使用量は 1GB 未満。IDYOM_HEAP_MB があればそちら)
MEMORY_SHARE = 0.8                # 並べる本数を決めるときに使ってよい主記憶の割合


def physical_memory_mb():
    """主記憶の量(MB)。分からなければ None"""
    try:
        return os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') // (1024 * 1024)
    except (ValueError, OSError, AttributeError):
        return None


def default_workers(heap_mb=None):
    """並べる本数の既定: CPU の数と、主記憶 ÷ 1 本のヒープ(IDYOM_HEAP_MB か既定)の小さい方(最低 1)"""
    heap = heap_mb or int(os.environ.get('IDYOM_HEAP_MB') or DEFAULT_WORKER_HEAP_MB)
    n = os.cpu_count() or 1
    mem = physical_memory_mb()
    if mem:
        n = min(n, int(mem * MEMORY_SHARE // heap))
    return max(1, n)


def combinations(items, n):
    """items から n 個を選ぶ組(元の並びを保つ。後ろを含まない組が先)"""
    items = list(items)
    if n > len(items):
        return []
    if n == 0:
        return [[]]
    if len(items) == n:
        return [items]
    return combinations(items[1:], n) + [[items[0]] + c for c in combinations(items[1:], n - 1)]


def _better(w1, w2):
    """w1 が w2 より良いか(小さいほど良い。None は評価値なし)"""
    if w1 is None:
        return False
    if w2 is None:
        return True
    return w1 < w2


class Search:
    """山登りの探索。evaluate_many(系の list) -> 評価値(float か None)の list を渡す。系は候補(文字列)の tuple"""

    def __init__(self, evaluate_many, log=None):
        self.evaluate_many = evaluate_many
        self.log = log or (lambda *a: None)
        self.cache = {}          # frozenset(系) -> 評価値
        self.history = []        # 評価した系と値(評価した順)

    def _weights(self, states):
        todo, seen = [], set()
        for s in states:
            key = frozenset(s)
            if key not in self.cache and key not in seen:
                seen.add(key)
                todo.append(s)
        if todo:
            for s, w in zip(todo, self.evaluate_many(todo)):
                self.cache[frozenset(s)] = w
                self.history.append((s, w))
        return [self.cache[frozenset(s)] for s in states]

    def _ranked(self, states):
        """系を評価して、良い順に並べた [(系, 値)]。同じ値は与えた並びの後ろが先(push してから安定に並べ替える形)"""
        weights = self._weights(states)
        recs = list(zip(states, weights))[::-1]
        return sorted(recs, key=lambda r: (r[1] is None, r[1] if r[1] is not None else 0.0))

    def run(self, features, start=()):
        start = tuple(start)
        cur = (start, self._weights([start])[0] if start else None)
        unused = [f for f in features if f not in start]
        while True:
            state, w = cur
            self.log(f'選んでいる系 {list(state)}、平均の IC {w}')
            if not unused:
                return cur
            nxt = None
            if len(state) > 2:
                back = self._ranked([tuple(c) for c in combinations(state, len(state) - 1)])
                if back and _better(back[0][1], w):
                    nxt = back[0]
            if nxt is None:
                fwd = self._ranked([(u,) + state for u in unused])
                if fwd and _better(fwd[0][1], w):
                    nxt = fwd[0]
            if nxt is None:
                return cur
            cur = nxt
            unused = [u for u in unused if u not in cur[0]]


def lisp_list(tokens):
    return '(' + ' '.join(tokens) + ')'


def select(idy, dataset_id, target='(cpitch)', basis='(cpitch cpint contour cpintfref)', models='both+', k=10, max_links=2,
           min_links=2, workers=None, log=None):
    """idyom: music_io.idyom.Idyom。戻り値 dict(source=選んだ系の文字列(select.lisp と同じ形)、mean_ic、evaluated=[(系の文字列, 値)]、
    workers、seconds)。workers=1 は 1 本ずつ(並べない)。データベースは読むだけ。交差検証の分け方のファイルがなければ、先に 1 回だけ評価して作る"""
    log = log or (lambda *a: None)
    t0 = time.time()
    heap = idy.heap_mb or int(os.environ.get('IDYOM_HEAP_MB') or DEFAULT_WORKER_HEAP_MB)
    idy.heap_mb = heap
    workers = workers or default_workers(heap)
    features = idy.candidates(basis, max_links=max_links, min_links=min_links)
    log(f'観点の選択: データセット {dataset_id}、候補 {len(features)} 個、並べる数 {workers}(1 本のヒープ {heap}MB)')
    n_target = len(target.strip('()').split())
    start = tuple(target.strip('()').split()) if (max_links < 2 and n_target > 1) else ()
    # 起動の前に交差検証の分け方のファイルがなければ、同時に書かないよう 1 本で先に作る
    warmed = []
    if not idy.has_resampling(dataset_id, k):
        warmed = [features[0]]
        log(f'  分け方のファイルがないので、{features[0]} を 1 本で先に評価して作る')

    def one(s):
        t = time.time()
        w = idy.evaluate(dataset_id, lisp_list(s), target=target, models=models, k=k)
        log(f'  評価 {lisp_list(s)} -> {w}({time.time() - t:.1f} 秒)')
        return w

    pool = cf.ThreadPoolExecutor(max_workers=workers)
    try:
        def evaluate_many(states):
            if warmed:
                first = states[0]
                w0 = one(first)
                warmed.clear()
                rest = list(pool.map(one, states[1:]))
                return [w0] + rest
            return list(pool.map(one, states))

        search = Search(evaluate_many, log=log)
        state, w = search.run(features, start=start)
    finally:
        pool.shutdown()
    return dict(source=lisp_list(state), mean_ic=w, workers=workers, seconds=time.time() - t0,
                evaluated=[(lisp_list(s), v) for s, v in search.history])
