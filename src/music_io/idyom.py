"""IDyOM(Pearce の予期の統計モデル、Common Lisp)とのやり取り(T48)

楽譜にも演奏にも使う共通の形:
    出来事(Event) = 時刻・音価(四分音符か秒など、列の中で同じ単位)・音高(整数。和音名などを整数にしたものでもよい)・
                     元の音符 ID の組・声部・句の印
    列(Sequence)  = 1 曲(または 1 演奏)の出来事の並びと、調号・長短・拍子
出来事の列から IDyOM の入力(:lisp の形。IDyOM のデータベースの形そのものの S 式)と対応表(曲の番号・出来事の番号 -> 音符 ID)を作り、
IDyOM の出力(出来事ごとの IC・エントロピー・確率)を対応表で音符 ID に戻す。和声(texture=harmony)では IDyOM が声部をまとめて
切り口(新しい音が鳴るたびに、そのとき鳴っている音すべて)を作るので、同じ規則で切り口を作って対応表にする(harmony_slices)。

IDyOM 本体(GPL-3)はリポジトリに入れない。リポジトリの外に入れたもの(環境変数 IDYOM_ENV。docs/score_analysis/idyom.md)を
scripts/score/idyom/run.sh(SBCL)で動かし、ファイルだけでやり取りする。IDyOM がない環境では Idyom.check() が分かる言葉で止まる。

結果のファイル(write_result / read_result): 1 行 1 出来事の TSV。頭の「# 」の行に設定・IDyOM の版・学習データを書く。
1 行目が RESULT_MARK のファイルだけをこのモジュールが書いたものとみなし、上書きする(それ以外は上書きしない)。
"""
import bisect
import gzip
import hashlib
import math
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from fractions import Fraction

from music_io import files

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
RUN_SH = os.path.join(ROOT, 'scripts', 'score', 'idyom', 'run.sh')
DEFAULT_ENV = '/Users/jun/git/8-Claude/idyom-env'
RESULT_MARK = '# music-analyzer IDyOM result'
TIMEBASE = 96   # IDyOM の時間の単位(全音符 = 96)。足りなければ倍にする(to_lisp)


class IdyomUnavailable(RuntimeError):
    """IDyOM(SBCL・Quicklisp・IDyOM 本体)が見つからない"""


@dataclass
class Event:
    """出来事。onset・dur は列の中で同じ単位(楽譜は四分音符を 1 とする Fraction、演奏は秒など)"""
    onset: object
    dur: object
    pitch: int
    note_ids: tuple = ()
    voice: int = 1
    phrase: int = 0          # 1: 句の頭、-1: 句の終わり(フェルマータ)、0: なし
    label: str = ''          # 和音名など(pitch が符号のとき、元の名前)


@dataclass
class Sequence:
    """1 曲(1 演奏)の出来事の列。barlength は四分音符の数(onset と同じ単位)、keysig は調号(シャープ +・フラット −)、mode は 0 長調・9 短調"""
    name: str
    events: list
    keysig: int = 0
    mode: int = 0
    barlength: object = None
    pulses: int = None
    info: dict = field(default_factory=dict)


# ---- 入力(:lisp)

def _ticks_per_unit(seqs, timebase):
    """onset・dur を整数にできる 1 単位あたりの刻み(四分音符 = timebase/4)。Fraction でなければ timebase/4 のまま丸める"""
    per = Fraction(timebase, 4)
    for s in seqs:
        vals = [x for e in s.events for x in (e.onset, e.dur)] + ([s.barlength] if s.barlength is not None else [])
        for v in vals:
            if isinstance(v, Fraction):
                while (v * per).denominator != 1:
                    per *= (v * per).denominator
    return per


def to_lisp(seqs, description, timebase=TIMEBASE):
    """出来事の列 -> IDyOM の :lisp の形の文字列と、実際に使った時間の単位(全音符あたり)。
    onset・dur が Fraction で 96 で割り切れないときは単位を細かくする(3 連符の 32 分音符など)。
    deltast(前の音の終わりからの間)・bioi(前の音の頭からの間)は声部ごとに求める"""
    per = _ticks_per_unit(seqs, timebase)
    tb = int(per * 4)

    def tick(x):
        v = Fraction(x) * per if isinstance(x, (int, Fraction)) else x * float(per)
        if isinstance(v, Fraction):
            if v.denominator != 1:
                raise ValueError(f'時刻 {x} が整数の刻みにならない')
            return int(v)
        return int(round(v))

    out = [f'({_q(description)} {tb} 60']
    for s in seqs:
        out.append(f'  ({_q(s.name)}')
        last = {}
        bar = tick(s.barlength) if s.barlength is not None else None
        for e in sorted(s.events, key=lambda e: (tick(e.onset), e.voice)):
            on, du = tick(e.onset), max(1, tick(e.dur))
            prev = last.get(e.voice)
            bioi = on - prev[0] if prev else 0
            deltast = max(0, on - prev[1]) if prev else 0
            last[e.voice] = (on, on + du)
            attrs = [('onset', on), ('dur', du), ('deltast', deltast), ('bioi', bioi), ('cpitch', int(e.pitch)),
                     ('keysig', int(s.keysig)), ('mode', int(s.mode))]
            if bar is not None:
                attrs += [('barlength', bar), ('pulses', int(s.pulses or 0))]
            attrs += [('phrase', int(e.phrase)), ('voice', int(e.voice))]
            out.append('   (' + ' '.join(f'(:{k} {v})' for k, v in attrs) + ')')
        out[-1] += ')'
    out[-1] += ')'
    return '\n'.join(out) + '\n', tb


def _q(s):
    return '"' + str(s).replace('\\', '\\\\').replace('"', '\\"') + '"'


def melody_table(seqs):
    """単旋律の対応表: [(曲の番号 1〜, 出来事の番号 1〜, 出来事)]。IDyOM の melody.id・note.id と同じ番号(onset の順)"""
    rows = []
    for ci, s in enumerate(seqs, 1):
        for ei, e in enumerate(sorted(s.events, key=lambda e: e.onset), 1):
            rows.append((ci, ei, e))
    return rows


@dataclass
class Slice:
    """和声の切り口: その時刻に鳴っている出来事(新しく鳴ったものと伸びているもの)"""
    onset: object
    dur: object
    events: list           # 鳴っている出来事(声部の順)
    new: list              # そのうち、この時刻に鳴り始めたもの

    @property
    def pitches(self):
        return tuple(sorted(e.pitch for e in self.events))

    @property
    def note_ids(self):
        return tuple(i for e in self.events for i in e.note_ids)

    @property
    def new_ids(self):
        return tuple(i for e in self.new for i in e.note_ids)


def harmony_slices(seq, voices=None):
    """IDyOM の :texture :harmony と同じ切り口(Conklin 2002 の full expansion): 新しい音が鳴る時刻ごとに、そのとき鳴っている
    出来事(前から伸びているものを含む)をまとめる。切り口の長さは次の切り口まで。どの声部も鳴っていない時刻は切り口にならない"""
    evs = [e for e in seq.events if voices is None or e.voice in voices]
    onsets = sorted({e.onset for e in evs})
    out = []
    for k, t in enumerate(onsets):
        sounding = sorted([e for e in evs if e.onset <= t < e.onset + e.dur], key=lambda e: (e.voice, e.pitch))
        if not sounding:
            continue
        nxt = onsets[k + 1] if k + 1 < len(onsets) else max(e.onset + e.dur for e in sounding)
        out.append(Slice(t, nxt - t, sounding, [e for e in sounding if e.onset == t]))
    return out


def harmony_table(seqs, voices=None):
    """和声の対応表: [(曲の番号, 切り口の番号, Slice)]"""
    return [(ci, si, sl) for ci, s in enumerate(seqs, 1) for si, sl in enumerate(harmony_slices(s, voices), 1)]


def write_resampling(path, folds, n):
    """交差検証の分け方のファイル(IDyOM の data/resampling/<データセット>-<k>.resample.gz)。
    folds: 分割ごとのテストの曲の番号(0 から、取り込んだ順)。すべての番号がちょうど 1 度ずつ現れること"""
    seen = sorted(i for f in folds for i in f)
    if seen != list(range(n)):
        raise ValueError('分割がすべての曲をちょうど 1 度ずつ含まない')
    parts = []
    for f in folds:
        test = sorted(f)
        train = [i for i in range(n) if i not in set(test)]
        parts.append(f"((TEST ({' '.join(map(str, test))})) (TRAIN ({' '.join(map(str, train))})))")
    text = '(' + '\n '.join(parts) + ')\n'
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    plain = path[:-3] if path.endswith('.gz') else path
    if os.path.exists(plain):
        os.remove(plain)
    with gzip.open(plain + '.gz', 'wt', encoding='ascii') as f:
        f.write(text)
    return plain + '.gz'


# ---- 出力

def read_output(path, columns=('probability', 'ic', 'entropy')):
    """IDyOM の .dat か、analyse.lisp の format=compact の表(空白・タブ区切り、1 行目が列名)を読む。
    戻り値: {(melody.id, note.id): {列: 値}}。数でない値(NA)は None"""
    out = {}
    with open(path, encoding='utf-8') as f:
        head = f.readline().split()
        idx = {c: head.index(c) for c in ('melody.id', 'note.id')}
        want = [(c, head.index(c)) for c in columns if c in head]
        missing = [c for c in columns if c not in head]
        if missing:
            raise ValueError(f'{path} に列がない: {missing}')
        for line in f:
            v = line.split()
            if not v:
                continue
            row = {}
            for c, i in want:
                try:
                    row[c] = float(v[i])
                except ValueError:
                    row[c] = None
            out[(int(v[idx['melody.id']]), int(v[idx['note.id']]))] = row
    return out


def attach(table, output):
    """対応表 [(曲, 出来事, 出来事か切り口)] に出力の値を付ける。出力にない行があれば ValueError(取り込みと対応表の食い違い)"""
    rows = []
    for ci, ei, obj in table:
        v = output.get((ci, ei))
        if v is None:
            raise ValueError(f'IDyOM の出力に 曲 {ci} の出来事 {ei} がない(取り込みと対応表が食い違う)')
        rows.append((ci, ei, obj, v))
    extra = len(output) - len(rows)
    if extra:
        raise ValueError(f'IDyOM の出力の行が対応表より {extra} 多い')
    return rows


def list_sha1(names):
    """学習データ(曲の名前の並び)の SHA-1(並びを改行でつないだもの)"""
    return hashlib.sha1('\n'.join(names).encode('utf-8')).hexdigest()


RESULT_COLUMNS = ('event', 'onset', 'dur', 'pitch', 'label', 'note_ids', 'new_ids', 'phrase', 'ic', 'entropy', 'probability')


def _fmt(x):
    if x is None:
        return ''
    if isinstance(x, float):
        return f'{x:.6f}'.rstrip('0').rstrip('.') if math.isfinite(x) else str(x)
    if isinstance(x, Fraction):
        return str(float(x)) if x.denominator != 1 else str(x.numerator)
    return str(x)


def write_result(path, rows, meta, overwrite_own=True):
    """結果の TSV を書く。rows: dict(event, onset, dur, pitch, label, note_ids(組), new_ids(組), ic, entropy, probability)。
    meta: 頭に書く {項目: 値}。path がすでにあり、このモジュールが書いたもの(1 行目が RESULT_MARK)でなければ files.FileExists"""
    own = False
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            own = f.readline().rstrip('\n') == RESULT_MARK
    lines = [RESULT_MARK] + [f'# {k}: {v}' for k, v in meta.items()]
    lines.append('\t'.join(RESULT_COLUMNS))
    for r in rows:
        vals = []
        for c in RESULT_COLUMNS:
            x = r.get(c)
            if c in ('note_ids', 'new_ids'):
                x = ','.join(x or ())
            vals.append(_fmt(x))
        lines.append('\t'.join(vals))
    files.write_text(path, '\n'.join(lines) + '\n', overwrite=own and overwrite_own)
    return path


def read_result(path):
    """write_result の TSV を読む。戻り値: (meta の dict, 行の list)。数の列は float、note_ids・new_ids は組"""
    meta, rows, head = {}, [], None
    with open(path, encoding='utf-8') as f:
        first = f.readline().rstrip('\n')
        if first != RESULT_MARK:
            raise ValueError(f'IDyOM の結果のファイルではない: {path}')
        for line in f:
            line = line.rstrip('\n')
            if line.startswith('# '):
                k, _, v = line[2:].partition(': ')
                meta[k] = v
            elif head is None:
                head = line.split('\t')
            elif line:
                v = dict(zip(head, line.split('\t')))
                for c in ('onset', 'dur', 'ic', 'entropy', 'probability'):
                    v[c] = float(v[c]) if v.get(c) not in (None, '') else None
                v['event'] = int(v['event'])
                v['phrase'] = int(v['phrase']) if v.get('phrase') not in (None, '') else 0
                for c in ('note_ids', 'new_ids'):
                    v[c] = tuple(x for x in v.get(c, '').split(',') if x)
                rows.append(v)
    return meta, rows


# ---- SBCL で IDyOM を動かす

class Idyom:
    """scripts/score/idyom/run.sh で IDyOM を動かす。work のフォルダにデータベース(idyom.sqlite)と IDyOM の作業のフォルダ
    (data/cache・data/models・data/resampling)を置く(既定のデータベース output/idyom/ とは別にできる)"""

    def __init__(self, work, env=None, heap_mb=None, log=None):
        self.work = os.path.abspath(work)
        self.env = env or os.environ.get('IDYOM_ENV') or DEFAULT_ENV
        self.heap_mb = heap_mb
        self.log = log

    @staticmethod
    def available(env=None):
        env = env or os.environ.get('IDYOM_ENV') or DEFAULT_ENV
        return bool(shutil.which('sbcl')) and os.path.exists(os.path.join(env, 'quicklisp', 'setup.lisp')) and os.path.exists(RUN_SH)

    def check(self):
        if not shutil.which('sbcl'):
            raise IdyomUnavailable('SBCL が見つかりません(brew install sbcl。手順は docs/score_analysis/idyom.md の 1 節)')
        if not os.path.exists(os.path.join(self.env, 'quicklisp', 'setup.lisp')):
            raise IdyomUnavailable(f'IDyOM(Quicklisp)が見つかりません: {self.env}(環境変数 IDYOM_ENV で場所を指す。docs/score_analysis/idyom.md の 1 節)')

    def version(self):
        """入れてある IDyOM の版(フォルダ名 idyom-<版> から)"""
        d = os.path.join(self.env, 'quicklisp', 'local-projects')
        names = sorted(n for n in os.listdir(d) if n.startswith('idyom')) if os.path.isdir(d) else []
        return names[-1].replace('idyom-', '') if names else '不明'

    def run(self, script, **kw):
        """run.sh <script> key=value ... を動かし、標準出力の key\\tvalue の行を dict の list で返す"""
        self.check()
        os.makedirs(self.work, exist_ok=True)
        env = dict(os.environ, IDYOM_ENV=self.env, IDYOM_DB=os.path.join(self.work, 'idyom.sqlite'),
                   IDYOM_ROOT=self.work + '/')
        if self.heap_mb:
            env['IDYOM_HEAP_MB'] = str(self.heap_mb)
        args = [RUN_SH, script] + [f'{k.replace("_", "-")}={v}' for k, v in kw.items() if v is not None]
        p = subprocess.run(args, env=env, cwd=self.work, capture_output=True, text=True)
        if self.log:
            self.log(p.stderr)
        if p.returncode != 0:
            raise RuntimeError(f'IDyOM が止まった({script}、終了コード {p.returncode}):\n{p.stderr[-3000:]}')
        res = []
        for line in p.stdout.splitlines():
            f = line.split('\t')
            if len(f) >= 3 and len(f) % 2 == 1:
                res.append(dict(kind=f[0], **{f[i]: f[i + 1] for i in range(1, len(f), 2)}))
        return res

    def init_db(self):
        return self.run('init-db')

    def import_lisp(self, path, dataset_id, description):
        return self.run('import', type='lisp', path=os.path.abspath(path), id=dataset_id, description=description)

    def candidates(self, basis='(cpitch cpint contour cpintfref)', max_links=2, min_links=2):
        """観点の選択の候補(IDyOM の generate-viewpoint-systems と同じ。evaluate.lisp mode=candidates)。Lisp の形の文字列の list"""
        res = self.run('evaluate', mode='candidates', basis=basis, max_links=max_links, min_links=min_links)
        return [x['source'] for x in res if x['kind'] == 'candidate']

    def has_resampling(self, dataset_id, k=10):
        """交差検証の分け方のファイルがあるか(なければ最初の評価が書く。並べて動かす前に作っておく)"""
        base = os.path.join(self.work, 'data', 'resampling', f'{dataset_id}-{k}.resample')
        return os.path.exists(base) or os.path.exists(base + '.gz')

    def evaluate(self, dataset_id, source, target='(cpitch)', models='both+', k=10):
        """観点の系 1 つの交差検証の曲ごとの平均 IC(select.lisp の山登りの 1 回の評価と同じ値)。予測する観点を含まない系は None。
        1 回ごとに SBCL を起動する(同時に何本動かしてもよい。データベースは読むだけ)"""
        res = self.run('evaluate', id=dataset_id, target=target, source=source, models=models, k=k)
        r = [x for x in res if x['kind'] == 'evaluated']
        if not r:
            raise RuntimeError('IDyOM の評価の結果の行がない')
        return None if r[-1]['mean_ic'] == 'nil' else float(r[-1]['mean_ic'])

    def analyse(self, dataset_id, out, target='(cpitch)', source='(cpitch)', models='both+', k=10, texture='melody',
                voices=None, pretraining=None, fmt='compact', **kw):
        """解析して出力のファイルのパスと要約(平均の IC など)を返す。fmt=compact は出来事ごとの IC・エントロピー・確率だけを書く"""
        res = self.run('analyse', id=dataset_id, target=target, source=source, models=models, k=k, texture=texture,
                       voices=voices, pretraining=pretraining, out=os.path.abspath(out) + '/', format=fmt, **kw)
        r = [x for x in res if x['kind'] == 'result']
        if not r:
            raise RuntimeError('IDyOM の解析の結果の行がない')
        out = dict(r[-1])
        paths = [x['path'] for x in res if x['kind'] == 'output']
        if paths:
            out['path'] = paths[-1]
        return out


# ---- 結果の置き場所と音符への対応(楽曲分析アプリの IDyOM のタブ・note_table・演奏の分析アプリが読む。T50)

RESULT_STREAMS = ('melody', 'bass', 'harmony', 'harmony_pcset_rel', 'chord_d_rel', 'chord_a', 'chord_b', 'chord_d')
DEFAULT_SHOWN = ('melody', 'bass', 'chord_d_rel')    # 画面の既定で出す流れ(ほかは選んで足す)
HARMONY_STREAM = 'chord_d_rel'                       # note_table の idyom_harmony_* に使う流れ(和音名 D を主音からの相対にしたもの。T49 の勧め)
NOTE_TABLE_STREAMS = (('melody', 'melody'), ('bass', 'bass'), ('harmony', None))   # (列の名前の中の語, 流れ。None は HARMONY_STREAM)
IDYOM_COLS = ['idyom_melody_ic', 'idyom_melody_entropy', 'idyom_bass_ic', 'idyom_bass_entropy',
              'idyom_harmony_ic', 'idyom_harmony_entropy']


def default_dir(analysis_dir=None):
    """結果の既定の置き場所: <分析の置き場所>/idyom(その下に bcmcl/・pedb/ など。置き場所は一般に探す)"""
    from music_io import analysis_tsv
    return os.path.join(analysis_dir or analysis_tsv.DEFAULT_DIR, 'idyom')


def find_results(idyom_dir, stem):
    """idyom_dir の下(サブフォルダを含む)から、楽譜のファイル名(拡張子なし)stem の結果の TSV を探す。
    ファイル名は <stem>.<流れ>.tsv。戻り値: [{'set': idyom_dir からの相対のフォルダ(直下なら ''), 'streams': {流れ: パス}}](set の名前順)"""
    if not idyom_dir or not os.path.isdir(idyom_dir):
        return []
    out = []
    for d, _, names in sorted(os.walk(idyom_dir)):
        streams = {}
        for n in sorted(names):
            if n.startswith(stem + '.') and n.endswith('.tsv'):
                s = n[len(stem) + 1:-4]
                if s and '.' not in s:
                    streams[s] = os.path.join(d, n)
        if streams:
            out.append(dict(set=os.path.relpath(d, idyom_dir) if d != idyom_dir else '', streams=streams))
    return out


def stream_order(streams):
    """流れの並び: 既知の流れは RESULT_STREAMS の順、そのほかは名前順で後ろに"""
    return sorted(streams, key=lambda s: (RESULT_STREAMS.index(s) if s in RESULT_STREAMS else len(RESULT_STREAMS), s))


def note_positions(notes, tpqn):
    """musicxml.read の音符 {id: {stime, ...}} -> {音符 ID: 位置(四分音符)}"""
    return {i: n['stime'] / tpqn for i, n in notes.items() if n.get('stime') is not None}


def event_spans(rows, note_q):
    """結果の行 -> 出来事ごとの位置: [{q(頭の位置。新しく鳴った音符の最初)、end(q + dur、次の出来事の頭を超えない)、ic、entropy、
    ids(行の note_ids)、new_ids、phrase、label、pitch}]。
    楽譜の音符 ID から位置が分かる行はそれを使う。分からない行(タイの続きの音符に付いた和音名など、musicxml.read がつないで落とした音符)は、
    行の onset(結果の時刻)から求める(結果の onset と楽譜の位置の差は、分かる行の中央値。弱起の空白など)。どちらも分からなければ飛ばす"""
    evs, pend = [], []
    for r in rows:
        ids = r.get('new_ids') or r.get('note_ids') or ()
        qs = [note_q[i] for i in ids if i in note_q]
        e = dict(q=min(qs) if qs else None, end=0, ic=r.get('ic'), entropy=r.get('entropy'), ids=tuple(r.get('note_ids') or ()),
                 new_ids=tuple(r.get('new_ids') or ()), phrase=r.get('phrase', 0), label=r.get('label', ''),
                 pitch=r.get('pitch'), onset=r.get('onset'), dur=r['dur'] or 0)
        (evs if qs else pend).append(e)
    diffs = sorted(e['q'] - e['onset'] for e in evs if e['onset'] is not None)
    shift = diffs[len(diffs) // 2] if diffs else 0.0
    for e in pend:
        if e['onset'] is not None and diffs:
            e['q'] = e['onset'] + shift
            evs.append(e)
    evs.sort(key=lambda e: e['q'])
    for e in evs:
        e['end'] = e['q'] + e.pop('dur')
        e.pop('onset')
    for a, b in zip(evs, evs[1:]):
        a['end'] = min(a['end'], b['q'])
    return evs


def values_by_note(rows, note_q, by_id):
    """結果の行の IC・エントロピーを楽譜の音符に付ける: {音符 ID: (ic, entropy)}。
    by_id=True: 行の note_ids の音符に(旋律・バス。1 つの音符が 1 つの出来事)。
    by_id=False: 音符の発音の位置を含む出来事(切り口・和音。q <= 位置 < end)の値(和声。その音を含む切り口・和音)"""
    evs = event_spans(rows, note_q)
    out = {}
    if by_id:
        for e in evs:
            for i in e['ids']:
                out[i] = (e['ic'], e['entropy'])
        return out
    qs = [e['q'] for e in evs]
    for i, q in note_q.items():
        k = bisect.bisect_right(qs, q + 1e-9) - 1
        if k >= 0 and q < evs[k]['end'] - 1e-9:
            out[i] = (evs[k]['ic'], evs[k]['entropy'])
    return out


def note_columns(idyom_dir, xml_path, harmony_stream=HARMONY_STREAM, set_name=None):
    """楽譜(MusicXML)の音符 ID ごとの idyom_*(IDYOM_COLS)の列: {音符 ID: {列: 値}}。
    結果がなければ {}(note_table では空の列になる)。旋律・バスは出来事の音符に、和声は harmony_stream の、その音符の発音の位置を含む
    切り口・和音の値を付ける。流れの結果がないものは付けない。set_name: 結果の置き場所(find_results の set)。なければ最初の組"""
    stem = os.path.splitext(os.path.basename(xml_path))[0]
    sets = find_results(idyom_dir, stem)
    if set_name is not None:
        sets = [s for s in sets if s['set'] == set_name]
    if not sets:
        return {}
    from music_io import musicxml
    tpqn, notes, _, _ = musicxml.read(xml_path)
    nq = note_positions(notes, tpqn)
    streams, out = sets[0]['streams'], {}
    for word, s in NOTE_TABLE_STREAMS:
        s = s or harmony_stream
        if s not in streams:
            continue
        try:
            _, rows = read_result(streams[s])
        except (ValueError, OSError):
            continue
        for i, (ic, ent) in values_by_note(rows, nq, by_id=word != 'harmony').items():
            out.setdefault(i, {}).update({f'idyom_{word}_ic': ic, f'idyom_{word}_entropy': ent})
    return out
