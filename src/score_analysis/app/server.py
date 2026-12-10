"""楽曲分析アプリのサーバー(ブラウザで開く。T39・T41)

起動: python3 scripts/score/analysis_app.py [--port 8767]
      ブラウザで http://127.0.0.1:8767/ を開く

楽譜: PEDB の楽譜(演奏フォルダの *.xml。同じファイル名は 1 つにまとめる)か、--dir から選ぶ MusicXML(.xml / .musicxml / .mxl)
画面: ページの楽譜(Verovio)に、和音(ローマ数字・機能の色)・調・終止・句の頭の帯を重ねる。推定を切り替え、2 つを比べる。楽譜の音を合成音で鳴らす。
      帯の上で直すと、楽譜ごとの分析の TSV(<analysis>/<楽譜名>.harmony.tsv)に人が直したファイルとして書く(POST /api/analysis。T41)。
      タブ(T56): (a) 和声(和音・調・終止)、(b) 句(句の頭・旋律の線)、(c) IDyOM(T50。結果は <analysis>/idyom/<組>/<楽譜名>.<流れ>.tsv、GET /api/idyom)
      和音の判定の単位(T55): (b') ha_direct を楽譜ごとの単位の指定(<analysis>/<楽譜名>.units.tsv)どおりに判定する推定 'ha' と、
      指定を変える POST /api/units(和声のタブ。分析の TSV が (b') を元にしていれば、変わった範囲だけ判定し直す)
安全の約束は annotator・viewer と同じ: Host ヘッダが localhost・IP 以外の要求は 403(music_io/webutil.py)。
書くのは分析の TSV と単位の指定だけ。music_io/files.py の上書きしない書き込みを使う(確かめが要るときは 409、前のものは .bak)
依存: music_io と score_analysis だけ(採譜・演奏の分析のコードは使わない)。描画に verovio
"""
import concurrent.futures
import glob
import json
import mimetypes
import os
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from music_io import files, musicxml, pedb, webutil
from score_analysis import chord_dnn, expert, harmony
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


class App:
    def __init__(self, data=None, dir=None, analysis_dir=None, methods_dir=None, expert_dir=None, evaluate=None, idyom_dir=None,
                 chord_model=None):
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
                if u.path not in ('/api/analysis', '/api/units'):
                    return self._send(404, {'error': 'not found'})
                n = int(self.headers.get('Content-Length') or 0)
                body = json.loads(self.rfile.read(n) if n else b'{}')
                if not isinstance(body, dict):
                    raise ValueError('要求の形が違います')
                if u.path == '/api/units':
                    return self._send(200, app.set_units(body.get('score', ''), body))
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
