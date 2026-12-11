"""楽曲分析アプリのサーバー(ブラウザで開く。T39・T41)

起動: python3 scripts/score/analysis_app.py [--port 8767]
      ブラウザで http://127.0.0.1:8767/ を開く

楽譜: PEDB の楽譜(演奏フォルダの *.xml。同じファイル名は 1 つにまとめる)か、--dir から選ぶ MusicXML(.xml / .musicxml / .mxl)
画面: ページの楽譜(Verovio)に、和音(ローマ数字・機能の色)・調・終止・句の頭の帯を重ねる。推定を切り替え、2 つを比べる。楽譜の音を合成音で鳴らす。
      帯の上で直すと、楽譜ごとの分析の TSV(<analysis>/<楽譜名>.harmony.tsv)に人が直したファイルとして書く(POST /api/analysis。T41)。
      タブ(T56): (a) 和声(和音・調・終止)、(b) 句(句の頭・旋律の線)、(c) IDyOM(T50。結果は <analysis>/idyom/<組>/<楽譜名>.<流れ>.tsv、GET /api/idyom)
      和音の判定の単位(T55): (b') ha_direct を楽譜ごとの単位の指定(<analysis>/<楽譜名>.units.tsv)どおりに判定する推定 'ha' と、
      指定を変える POST /api/units(和声のタブ。分析の TSV が (b') を元にしていれば、変わった範囲だけ判定し直す)
      手法のタブ(T44): 結果のファイルを読み込む POST /api/methods/import(T61。ha_rule_e・外部の手法。任意のパスを読む API なので、
      Host の検査・手法名と結果のパスの検査・読むだけ・誤りに中身を含めない、を守る)、手法の一覧 GET /api/methods、手法を走らせる POST /api/methods/run(画面を止めないように別のスレッドの処理。
      進み具合は GET /api/job?id=、止めるのは POST /api/job/stop)、結果を消す POST /api/methods/delete、
      専門家の注釈との一致(全楽譜。compare_methods と同じ数え方)は POST /api/methods/accuracy の処理で求める
      リズムのタブ(T44): GET /api/rhythm(score_analysis/rhythm.py。読むだけ)
安全の約束は annotator・viewer と同じ: Host ヘッダが localhost・IP 以外の要求は 403(music_io/webutil.py)。
書くのは分析の TSV と単位の指定と、手法のタブで作る・消す手法ごとの結果(<methods>/<手法>/)だけ。music_io/files.py の
上書きしない書き込みを使う(確かめが要るときは 409、前のものは .bak。人が直した手法の結果を作り直す・消すときも同じ)
依存: music_io と score_analysis だけ(採譜・演奏の分析のコードは使わない)。描画に verovio
"""
import concurrent.futures
import glob
import itertools
import json
import mimetypes
import os
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from music_io import files, musicxml, pedb, webutil
from score_analysis import chord_dnn, expert, harmony, methods, rhythm
from score_analysis.app import analysis

STATIC = os.path.abspath(os.path.join(os.path.dirname(__file__), 'static'))
SCORE_EXTS = ('.xml', '.musicxml', '.mxl')
# ページの楽譜。段の間(spacingSystem)を広めにして、段の下に分析の帯(比べるときは 2 段)を重ねる場所を空ける
VEROVIO = {'pageWidth': 2100, 'pageHeight': 60000, 'scale': 35, 'adjustPageHeight': True, 'footer': 'none',
           'header': 'none', 'svgAdditionalAttribute': ['measure@n'], 'svgViewBox': True, 'spacingSystem': 26,
           'mnumInterval': 1}
# verovio は(プロセスで)最初に使ったスレッドでしか正しく動かないので、描画はプロセスで 1 本のスレッドで行う
RENDER_THREAD = concurrent.futures.ThreadPoolExecutor(max_workers=1)


def render_svg(data, options=None):
    """MusicXML の文字列を Verovio で SVG にする(ページはつなぐ)。描画のスレッドから呼ぶこと"""
    import verovio
    tk = verovio.toolkit()
    tk.setOptions(options or VEROVIO)
    if not tk.loadData(data):
        raise ValueError('楽譜の描画に失敗しました: ' + tk.getLog()[-300:])
    return ''.join(tk.renderToSVG(p) for p in range(1, tk.getPageCount() + 1))


class Job:
    """別のスレッドで動く処理(手法を走らせる・注釈との一致を求める)。画面は GET /api/job で進み具合を見る"""
    _ids = itertools.count(1)

    def __init__(self, kind, label):
        self.id = str(next(Job._ids))
        self.kind, self.label = kind, label
        self.state, self.done, self.total, self.current, self.message = 'running', 0, 0, '', ''
        self.log, self.result, self.stop = [], None, False
        self.started, self.finished = time.time(), None

    def to_json(self):
        return dict(id=self.id, kind=self.kind, label=self.label, state=self.state, done=self.done, total=self.total,
                    current=self.current, message=self.message, log=self.log[-20:], result=self.result,
                    seconds=round((self.finished or time.time()) - self.started, 1))


class App:
    def __init__(self, data=None, dir=None, analysis_dir=None, methods_dir=None, expert_dir=None, evaluate=None, idyom_dir=None,
                 chord_model=None, summarize=None):
        self.root = pedb.data_dir(data)
        self.dir = os.path.abspath(os.path.expanduser(dir or os.getcwd()))
        self.analysis_dir = os.path.abspath(analysis_dir or harmony.DEFAULT_DIR)
        self.methods_dir = os.path.abspath(methods_dir or os.path.join(self.analysis_dir, 'methods'))
        self.expert_dir = expert_dir
        self.idyom_dir = os.path.abspath(idyom_dir or os.path.join(self.analysis_dir, 'idyom'))   # IDyOM の結果(T49・T54。T50 で表示)
        self.evaluate = evaluate   # 手法ごとの精度(注釈のある曲)。(楽譜, [{id, label, h, missing}]) -> 表。None なら出さない
        self.svg_cache = {}
        # (b') ha_direct の重み(T55): None なら chord_dnn.model_path() の順(--chord-model > CHORD_DNN_MODEL > models/)、False なら使わない
        self.chord_model = False if chord_model is False else os.path.abspath(chord_dnn.model_path(chord_model))
        # 手法のタブ(T44): 手法ごとの精度を全楽譜でまとめる関数(scripts/score/analysis_app.py が compare_methods で渡す。None なら出さない)
        self.summarize = summarize
        self.jobs, self.job_lock = {}, threading.Lock()

    def dirs(self):
        return (self.analysis_dir, self.methods_dir, self.expert_dir)

    @property
    def cm(self):
        return self.chord_model or None

    def scores(self):
        """PEDB の楽譜の一覧(同じファイル名は最初の演奏フォルダのものだけ): [{id, name, perf, expert, tsv}]"""
        out, seen = [], set()
        if os.path.isdir(self.root):
            for perf in pedb.list_performances(self.root):
                for x in sorted(glob.glob(os.path.join(self.root, perf, '*.xml'))):
                    name = os.path.basename(x)
                    if name in seen:
                        continue
                    seen.add(name)
                    sp = analysis.shared_path(x, self.analysis_dir)
                    tsv = ('edited' if harmony.is_edited(sp) else 'file') if os.path.exists(sp) else ''
                    out.append(dict(id='pedb:' + perf, name=os.path.splitext(name)[0], perf=perf,
                                    expert=expert.find(x, self.expert_dir) is not None, tsv=tsv))
        return dict(pedb=sorted(out, key=lambda s: s['name']), data=self.root, dir=self.dir,
                    analysis_dir=self.analysis_dir, methods_dir=self.methods_dir)

    def browse(self, dir=None):
        """フォルダの中身: フォルダと楽譜(隠しファイルは除く)"""
        d = os.path.abspath(os.path.expanduser(dir)) if dir else self.dir
        if not os.path.isdir(d):
            raise ValueError(f'フォルダがありません: {d}')
        try:
            children = sorted(os.scandir(d), key=lambda e: e.name.lower())
        except PermissionError:
            raise ValueError(f'このフォルダは読めません: {d}')
        dirs, items = [], []
        for e in children:
            if e.name.startswith('.'):
                continue
            try:
                if e.is_dir():
                    dirs.append(e.name)
                elif e.is_file() and os.path.splitext(e.name)[1].lower() in SCORE_EXTS:
                    st = e.stat()
                    items.append(dict(name=e.name, kind='score', size=st.st_size, mtime=st.st_mtime))
            except OSError:
                continue
        parent = os.path.dirname(d)
        return dict(dir=d, parent=parent if parent != d else None, dirs=dirs, files=items)

    def xml_path(self, score):
        """楽譜の指定(pedb:<演奏名> / file:<パス>)-> MusicXML のパス"""
        if not score:
            raise ValueError('楽譜を選んでください')
        if score.startswith('pedb:'):
            perf = score[5:]
            if os.sep in perf or perf.startswith('.'):
                raise ValueError(f'演奏名が不正です: {perf}')
            xs = sorted(glob.glob(os.path.join(self.root, perf, '*.xml')))
            if not xs:
                raise ValueError(f'楽譜(MusicXML)がありません: {os.path.join(self.root, perf)}')
            return xs[0]
        path = os.path.abspath(os.path.expanduser(score[5:] if score.startswith('file:') else score))
        if not os.path.isfile(path):
            raise ValueError(f'楽譜のファイルがありません: {path}')
        if os.path.splitext(path)[1].lower() not in SCORE_EXTS:
            raise ValueError(f'楽譜(.xml / .musicxml / .mxl)ではありません: {path}')
        return path

    def render(self, score):
        """ページの楽譜の SVG(音符に id n-<音符ID> を付ける。画面で音符の横の位置を探すため)"""
        xml = self.xml_path(score)
        key = (xml, os.path.getmtime(xml))
        if key not in self.svg_cache:
            t0 = time.time()
            data = musicxml.colored(xml, {}, ids=True)
            svg = RENDER_THREAD.submit(render_svg, data).result()
            self.svg_cache = {key: dict(svg=svg, seconds=round(time.time() - t0, 2))}   # 直近の 1 つだけ持つ
        return dict(self.svg_cache[key], score=os.path.basename(xml), path=xml)

    def analysis(self, score, source=None, compare=None, psource=None, pcompare=None):
        xml = self.xml_path(score)
        return dict(analysis.get(xml, source, compare, *self.dirs(), psid=psource, pcompare=pcompare, chord_model=self.cm), path=xml)

    def idyom(self, score, set_name=None):
        """IDyOM のタブ(T50): 結果(流れごとの IC・エントロピー・設定)。なければ available が False(「まだ解析していない」)"""
        return analysis.idyom(self.xml_path(score), self.idyom_dir, set_name)

    def save(self, score, body):
        """画面の修正を楽譜ごとの分析の TSV に書く(analysis.save)。返すのは書いた後の画面の中身"""
        xml = self.xml_path(score)
        return dict(analysis.save(xml, body, *self.dirs(), chord_model=self.cm), path=xml)

    def set_units(self, score, body):
        """和音の判定の単位の指定を変える(analysis.set_units、T55)。返すのは書いた後の画面の中身"""
        xml = self.xml_path(score)
        return dict(analysis.set_units(xml, body, *self.dirs(), chord_model=self.cm), path=xml)

    def accuracy(self, score):
        """専門家の注釈のある楽譜で、推定ごとの注釈との一致(scripts/score/compare_methods.py と同じ数え方)"""
        xml = self.xml_path(score)
        if self.evaluate is None:
            return dict(available=False, reason='精度の計算(compare_methods)が使えません')
        info = expert.find(xml, self.expert_dir)
        if info is None:
            return dict(available=False, reason='この楽譜には専門家の注釈がありません(精度は注釈のある曲だけ)')
        items = []
        for s in analysis.sources(xml, *self.dirs(), chord_model=self.cm):
            if s['kind'] in ('error',) or s['id'] == 'expert' or (s['id'] == 'file' and s['kind'] == 'expert'):
                continue
            h, miss = analysis.load(xml, s['id'], *self.dirs(), chord_model=self.cm)
            items.append(dict(id=s['id'], label=s['label'], h=h, missing=miss))
        return dict(available=True, **self.evaluate(xml, info, items))


    # ---------------------------------------------------------------- 手法のタブ(T44)

    def pedb_xmls(self):
        """PEDB のすべての楽譜(method_tsv.py の既定と同じ: 演奏フォルダの *.xml。同じファイル名は methods.run が 1 つにする)"""
        return sorted(glob.glob(os.path.join(self.root, '*-p[0-9]', '*.xml'))) if os.path.isdir(self.root) else []

    def _describe_fix(self, d):
        if d['name'].split('-')[0] == methods.HA_DIRECT and self.chord_model is False:
            d.update(runnable=False, reason="(b') の重みを使わない設定で起動しています")
        return d

    def methods_list(self, score=None):
        """手法の一覧(methods.listing)と、(b') の手法名の選び方。動いている処理があれば job"""
        xml = self.xml_path(score) if score else None
        xs = self.pedb_xmls()
        rows = [self._describe_fix(r) for r in methods.listing(self.methods_dir, xs, self.chord_model or None, current=xml)]
        running = next((j.to_json() for j in self.jobs.values() if j.state == 'running'), None)
        return dict(methods=rows, methods_dir=self.methods_dir, n_scores=len({methods.stem_of(x) for x in xs}),
                    score=os.path.basename(xml) if xml else None, accuracy=self.summarize is not None, job=running,
                    ha=dict(units=list(chord_dnn.UNITS), hows=list(chord_dnn.HOWS), singles=['none', 'carry', 'pool', 'keep']))

    def _targets(self, body):
        scope = body.get('scope', 'score')
        if scope == 'all':
            xs = self.pedb_xmls()
            if not xs:
                raise ValueError(f'PEDB の楽譜がありません: {self.root}')
            return xs
        if scope != 'score':
            raise ValueError(f'範囲が読めません: {scope}')
        return [self.xml_path(body.get('score', ''))]

    def _method_name(self, body):
        m = (body.get('method') or '').strip()
        if body.get('ha'):   # (b') の単位・まとめ方・1 音の切り口から手法名を組み立てる
            h = body['ha']
            m = methods.ha_name(h.get('unit', 'measure'), h.get('how', 'prob'), h.get('single', 'none'))
        if not m or '/' in m or os.sep in m or m.startswith('.'):
            raise ValueError(f'手法の名前が不正です: {m!r}')
        return m

    def start_job(self, kind, label, fn):
        """fn(job) を別のスレッドで動かす。動いている処理があれば ValueError(同時には 1 つ)"""
        with self.job_lock:
            if any(j.state == 'running' for j in self.jobs.values()):
                raise ValueError('ほかの処理が動いています。終わるか止めてから')
            job = Job(kind, label)
            self.jobs = {k: v for k, v in self.jobs.items() if time.time() - v.started < 3600}
            self.jobs[job.id] = job

        def work():
            try:
                job.result = fn(job)
                job.state = 'stopped' if job.stop else 'done'
            except Exception as e:   # 処理の誤りは画面に出す
                traceback.print_exc()
                job.state, job.message = 'error', f'{type(e).__name__}: {e}'
            job.finished = time.time()
        threading.Thread(target=work, daemon=True).start()
        return job.to_json()

    def job(self, jid):
        j = self.jobs.get(jid)
        if j is None:
            raise ValueError(f'処理がありません: {jid}')
        return j.to_json()

    def job_stop(self, jid):
        j = self.jobs.get(jid)
        if j is None:
            raise ValueError(f'処理がありません: {jid}')
        j.stop = True
        return j.to_json()

    def methods_run(self, body):
        """手法を走らせる(楽譜 1 つか全楽譜)。人が直した結果があれば、overwrite(.bak を残して書き直す)か skip_edited(書かない)が
        なければ 409(extra に edited のパス)。作れない手法(ha_rule_e・外部)は 400 で理由"""
        m = self._method_name(body)
        d = self._describe_fix(methods.describe(m, self.chord_model or None))
        if not d['runnable']:
            raise ValueError(f'{m} は「作る」ではなく、結果のファイルを読み込んで作ります: {d["reason"]}' if d['importable']
                             else f'{m} はアプリからは作れません: {d["reason"]}')
        xs = self._targets(body)
        overwrite = bool(body.get('overwrite'))
        if not overwrite and not body.get('skip_edited'):
            _, edited = methods.plan_delete(m, xs, self.methods_dir)
            if edited:
                raise files.FileExists(edited[0], f'{m} の結果に人が直したものが {len(edited)} 個あります。作り直すなら確かめてください',
                                       suggestion=None, extra=dict(edited=edited, kind='run', method=m))
        return self._start_run(m, xs, body, overwrite, f'{m} を作る')

    def _start_run(self, m, xs, body, overwrite, title, result=None, fmt='labels'):
        """手法を別のスレッドで走らせる(作る・読み込む共通)。result があれば結果のファイルを読み込む(T61)"""
        model_path = self.chord_model or None
        scope = '全楽譜' if body.get('scope') == 'all' else os.path.basename(xs[0])

        def fn(job):
            def progress(k, n, x):
                job.done, job.total, job.current = k, n, os.path.basename(x) if x else ''
            c = methods.run(m, xs, self.methods_dir, overwrite, model_path=model_path, log=job.log.append, progress=progress,
                            cancelled=lambda: job.stop, result=result, fmt=fmt)
            job.message = (f"{m}: {c['n']} 曲のうち 書いた {c['written']}" + (f"、人が直したので書かなかった {c['edited']}" if c['edited'] else '')
                           + (f"、結果がない {c['missing']}" if c['missing'] else '')
                           + (f"、読めなかった {c['failed']}" if c['failed'] else '') + ('(途中で止めました)' if c['stopped'] else ''))
            if result and c['failed'] and not c['written'] and not c['edited'] and not c['stopped']:   # 1 つも読めなければ失敗として出す
                raise ValueError(job.message + '。' + (job.log[-1] if job.log else ''))
            return dict(c, method=m)
        return self.start_job('run', f'{title}({scope})', fn)

    def methods_import(self, body):
        """結果のファイル(ha_rule_e の Algorithm E の出力・外部の手法のラベルの表)を読み込んで methods/<手法>/ の結果を作る(T61)。
        楽譜 1 つか全楽譜。書き込みの規則は methods_run と同じ(人が直した結果は overwrite か skip_edited がなければ 409)。
        読むだけで、元のファイルは変えない。誤りの文言にファイルの中身は含めない"""
        m = (body.get('method') or '').strip() if isinstance(body.get('method'), str) else body.get('method')
        fmt, result = methods.check_import(m, body.get('result'), body.get('format') or 'labels')
        xs = self._targets(body)
        if body.get('scope', 'score') == 'score' and methods.find_result(result, xs[0]) is None:
            stem = methods.stem_of(xs[0]).replace('.harmony.tsv', '')
            raise ValueError(f'フォルダの中にこの楽譜の結果がありません(<{stem}>.tsv / .csv / .txt か <{stem}>_*.xml が 1 つ): {result}')
        overwrite = bool(body.get('overwrite'))
        if not overwrite and not body.get('skip_edited'):
            _, edited = methods.plan_delete(m, xs, self.methods_dir)
            if edited:
                raise files.FileExists(edited[0], f'{m} の結果に人が直したものが {len(edited)} 個あります。読み込み直すなら確かめてください',
                                       suggestion=None, extra=dict(edited=edited, kind='import', method=m))
        return self._start_run(m, xs, body, overwrite, f'{m} を読み込む', result, fmt)

    def methods_delete(self, body):
        """手法の結果を消す(楽譜 1 つか全楽譜)。人が直したものがあれば confirm がなければ 409、confirm なら .bak に残して消す"""
        m = self._method_name(body)
        xs = self._targets(body)
        if any(j.state == 'running' and j.kind == 'run' for j in self.jobs.values()):
            raise ValueError('手法を作っている途中です。終わるか止めてから')
        r = methods.delete(m, xs, self.methods_dir, confirm=bool(body.get('confirm')))
        return dict(r, method=m)

    def methods_accuracy(self):
        """専門家の注釈のある PEDB の楽譜で、手法ごとの結果を注釈と比べる処理を始める(compare_methods と同じ数え方。summarize)"""
        if self.summarize is None:
            raise ValueError('精度の計算(compare_methods)が使えません')
        names = methods.folders(self.methods_dir)

        def fn(job):
            seen, targets = set(), []
            for x in self.pedb_xmls():
                if methods.stem_of(x) in seen:
                    continue
                seen.add(methods.stem_of(x))
                info = expert.find(x, self.expert_dir)
                if info is not None:
                    targets.append((x, info))
            job.total = len(targets)
            entries = []
            for k, (x, info) in enumerate(targets):
                if job.stop:
                    break
                job.done, job.current = k, os.path.basename(x)
                items = []
                for m in names:
                    if not os.path.exists(methods.method_path(m, x, self.methods_dir)):
                        continue
                    try:
                        h, miss = analysis.load(x, 'method:' + m, *self.dirs(), chord_model=self.cm)
                    except ValueError as e:
                        job.log.append(f'{m} {os.path.basename(x)}: 読めません({e})')
                        continue
                    items.append(dict(id='method:' + m, label=m, h=h, missing=miss))
                entries.append(dict(xml=x, info=info, items=items))
            job.done = len(targets)
            job.message = f"注釈のある {len({e['info']['piece'] for e in entries})} 曲・{len(names)} 手法"
            return self.summarize(entries, names)
        return self.start_job('accuracy', '専門家の注釈との一致(全楽譜)', fn)

    # ---------------------------------------------------------------- リズムのタブ(T44)

    def rhythm(self, score):
        """リズムの情報(score_analysis/rhythm.py)を画面に渡す形にする。音符ごとの値は [拍節の重み, シンコペーション, IMA(0〜1), 順位の差]"""
        xml = self.xml_path(score)
        r = rhythm.analyze_xml(xml)
        notes = {i: [v['metric_weight'], v['syncopation'], v['ima_norm'], v['ima_rank_diff']] for i, v in r['notes'].items()}
        return dict(onsets=r['onsets'], grid=r['grid'], spectral=r['spectral'], syncopations=r['syncopations'], stats=r['stats'],
                    grid_unit=r['grid_unit'], notes=notes, level_ja=rhythm.LEVEL_JA, path=xml)


def make_handler(app, extra_hosts=()):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send(self, code, body, ctype='application/json; charset=utf-8'):
            if isinstance(body, (dict, list)):
                body = json.dumps(body, ensure_ascii=False, default=lambda o: None if o != o else float(o)).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def _host_ok(self):
            # DNS リバインディング対策: Host ヘッダが localhost・IP・--host の名前以外なら 403
            if webutil.host_allowed(self.headers.get('Host', ''), extra_hosts):
                return True
            self._send(403, {'error': webutil.HOST_ERROR})
            return False

        def do_GET(self):
            if not self._host_ok():
                return
            try:
                u = urllib.parse.urlparse(self.path)
                q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
                if u.path == '/api/scores':
                    return self._send(200, app.scores())
                if u.path == '/api/browse':
                    return self._send(200, app.browse(q.get('dir', '').strip() or None))
                if u.path == '/api/render':
                    return self._send(200, app.render(q.get('score', '')))
                if u.path == '/api/analysis':
                    return self._send(200, app.analysis(q.get('score', ''), q.get('source'), q.get('compare'),
                                                        q.get('psource'), q.get('pcompare')))
                if u.path == '/api/idyom':
                    return self._send(200, app.idyom(q.get('score', ''), q.get('set')))
                if u.path == '/api/accuracy':
                    return self._send(200, app.accuracy(q.get('score', '')))
                if u.path == '/api/methods':
                    return self._send(200, app.methods_list(q.get('score', '') or None))
                if u.path == '/api/job':
                    return self._send(200, app.job(q.get('id', '')))
                if u.path == '/api/rhythm':
                    return self._send(200, app.rhythm(q.get('score', '')))
                if u.path.startswith('/api/'):
                    return self._send(404, {'error': 'not found'})
                rel = urllib.parse.unquote(u.path).strip('/') or 'index.html'
                f = os.path.normpath(os.path.join(STATIC, rel))
                if not f.startswith(STATIC + os.sep) or not os.path.isfile(f):
                    return self._send(404, {'error': 'not found'})
                ctype = mimetypes.guess_type(f)[0] or 'application/octet-stream'
                if ctype.startswith('text/') or ctype.endswith('javascript'):
                    ctype += '; charset=utf-8'
                self._send(200, open(f, 'rb').read(), ctype)
            except (ValueError, KeyError, FileNotFoundError) as e:
                self._send(400, {'error': str(e)})
            except ImportError as e:
                self._send(400, {'error': f'楽譜の描画には verovio が必要です(uv sync --locked --all-extras): {e}'})
            except Exception as e:
                traceback.print_exc()
                self._send(500, {'error': f'{type(e).__name__}: {e}'})

        def do_POST(self):
            if not self._host_ok():
                return
            try:
                u = urllib.parse.urlparse(self.path)
                if u.path not in ('/api/analysis', '/api/units', '/api/methods/run', '/api/methods/delete', '/api/methods/accuracy',
                                  '/api/methods/import', '/api/job/stop'):
                    return self._send(404, {'error': 'not found'})
                n = int(self.headers.get('Content-Length') or 0)
                body = json.loads(self.rfile.read(n) if n else b'{}')
                if not isinstance(body, dict):
                    raise ValueError('要求の形が違います')
                if u.path == '/api/units':
                    return self._send(200, app.set_units(body.get('score', ''), body))
                if u.path == '/api/methods/run':
                    return self._send(200, app.methods_run(body))
                if u.path == '/api/methods/import':
                    return self._send(200, app.methods_import(body))
                if u.path == '/api/methods/delete':
                    return self._send(200, app.methods_delete(body))
                if u.path == '/api/methods/accuracy':
                    return self._send(200, app.methods_accuracy())
                if u.path == '/api/job/stop':
                    return self._send(200, app.job_stop(body.get('id', '')))
                self._send(200, app.save(body.get('score', ''), body))
            except files.FileExists as e:
                self._send(409, e.to_json())
            except (ValueError, KeyError, TypeError, FileNotFoundError) as e:
                self._send(400, {'error': str(e)})
            except Exception as e:
                traceback.print_exc()
                self._send(500, {'error': f'{type(e).__name__}: {e}'})
    return Handler


def serve(port=8767, host='127.0.0.1', open_browser=True, browser=None, **kw):
    app = App(**kw)
    httpd = webutil.bind_server(ThreadingHTTPServer, host, port, make_handler(app, extra_hosts=(host,)))
    url = f'http://{host}:{port}/'
    print(f'楽曲分析: {url}  終了は Ctrl+C', flush=True)
    if open_browser:
        webutil.open_browser_later(url, browser)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
