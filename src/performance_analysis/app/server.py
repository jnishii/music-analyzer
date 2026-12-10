"""演奏の分析アプリ(ブラウザで開く)のサーバー(T42)

楽譜の情報(和声・句など)が演奏表現にどう反映されているかを見る。演奏のデータは直さない(読むだけ。何も書かない)。
画面は採譜 GUI(annotator)に近い横のタイムライン: 上から 1段の楽譜、和声・句の帯、MIDI ロール
(楽譜に従って予測した発音と実際の発音のずれ)、グラフ(局所テンポ・ずれ・強さ・伸び縮み・IDyOM の IC)。
タブ「重ね描き」「分析」は同じ曲の演奏を集めた画面(T43。音符ごとの表の CSV を読む。compare.py)。データの作り方は data.py。

起動: python3 scripts/performance/performance_app.py [--port 8768]
API
  GET /api/options                      選べる演奏(PEDB・採譜 GUI のプロジェクト)
  GET /api/performance?perf=...         画面のデータ(file のときは midi=・score=・audio= のパス)
  GET /api/audio?perf=...               演奏の録音(あるときだけ)
  GET /api/pieces                       同じ曲ごとの PEDB の演奏(重ね描き・分析の画面の曲の選択。T43)
  GET /api/overlay?piece=...            同じ曲の演奏を楽譜の拍で重ねるデータ(局所テンポ・伸び縮み・ずれ・強さ)
  GET /api/analysis?piece=...           位置の区分ごとの演奏の分布(箱ひげ)と IDyOM の IC とずれの対応
安全: Host ヘッダが localhost・IP 以外の要求は 403(music_io/webutil.py)。外部に公開しない(127.0.0.1 で待ち受ける)前提。
"""
import json
import mimetypes
import os
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from alignment import notation
from music_io import pedb, webutil

from performance_analysis.app import compare, data

STATIC = os.path.abspath(os.path.join(os.path.dirname(__file__), 'static'))
CACHE_SIZE = 4


class App:
    def __init__(self, data_dir=None, projects='output/annotator', analysis_dir=None, half_beats=4.0, tempo_method='adaptive',
                 idyom_dir=None, tables='output/note_tables/notes', perf_idyom='output/performance_analysis/idyom'):
        self.root = pedb.data_dir(data_dir)
        self.projects = os.path.abspath(projects) if projects else None
        self.analysis_dir = analysis_dir   # 楽曲分析の TSV の置き場所(None なら music_io.analysis_tsv.DEFAULT_DIR)
        self.idyom_dir = idyom_dir         # IDyOM の結果の置き場所(None なら <analysis_dir>/idyom。T50)
        self.tables = os.path.abspath(tables)        # 音符ごとの表の CSV(T43 の重ね描き・分析。読むだけ)
        self.perf_idyom = os.path.abspath(perf_idyom)  # T52 の演奏の IDyOM の結果(regress.json と演奏のリズムの IC)
        self.compare = compare.Compare(self.root, self.tables, analysis_dir, idyom_dir, self.perf_idyom)
        self.half_beats, self.tempo_method = half_beats, tempo_method
        self.cache, self.lock = {}, threading.Lock()
        self.render_thread = notation.RENDER_THREAD   # Verovio は1本のスレッドで(annotator・viewer と共有)

    def options(self):
        return dict(data.options(self.root, self.projects), data_dir=self.root, projects=self.projects)

    def _spec(self, q):
        return data.resolve(q.get('perf'), self.root, self.projects, q.get('midi'), q.get('score'), q.get('audio'))

    def performance(self, q):
        spec = self._spec(q)
        hp = data.analysis_path(spec, self.analysis_dir)
        stamp = tuple(os.path.getmtime(p) for p in data.source_files(spec))
        key = (q.get('perf'), q.get('midi'), q.get('score'), q.get('audio'), stamp,
               os.path.getmtime(hp) if os.path.exists(hp) else None, data.idyom_stamp(spec, self.analysis_dir, self.idyom_dir))
        with self.lock:
            if key in self.cache:
                return self.cache[key]
        t0 = time.time()
        res = data.build(spec, self.analysis_dir, self.half_beats, self.tempo_method, self.idyom_dir, self.perf_idyom)
        xml, span = res.pop('strip_xml'), res.pop('span')
        res['strip_svg'] = self.render_thread.submit(notation.render_strip, xml, span,
                                                     (spec['xml'], os.path.getmtime(spec['xml']))).result()
        res['seconds'] = round(time.time() - t0, 2)
        with self.lock:
            self.cache[key] = res
            while len(self.cache) > CACHE_SIZE:
                self.cache.pop(next(iter(self.cache)))
        return res

    def audio_path(self, q):
        spec = self._spec(q)
        if not spec['audio']:
            raise ValueError('この演奏には録音がありません')
        return spec['audio']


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
                if u.path == '/api/options':
                    return self._send(200, app.options())
                if u.path == '/api/performance':
                    return self._send(200, app.performance(q))
                if u.path == '/api/pieces':
                    return self._send(200, dict(pieces=app.compare.pieces(), tables=app.tables, perf_idyom=app.perf_idyom))
                if u.path == '/api/overlay':
                    return self._send(200, app.compare.overlay(q.get('piece', '')))
                if u.path == '/api/analysis':
                    return self._send(200, app.compare.analysis(q.get('piece', '')))
                if u.path == '/api/audio':
                    path = app.audio_path(q)
                    ctype = mimetypes.guess_type(path)[0] or 'application/octet-stream'
                    with open(path, 'rb') as f:
                        return self._send(200, f.read(), ctype)
                rel = u.path.strip('/') or 'index.html'
                f = os.path.normpath(os.path.join(STATIC, rel))
                if not f.startswith(STATIC + os.sep) or not os.path.isfile(f):
                    return self._send(404, {'error': 'not found'})
                ctype = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css'}.get(
                    os.path.splitext(f)[1], 'application/octet-stream') + '; charset=utf-8'
                self._send(200, open(f, 'rb').read(), ctype)
            except (ValueError, KeyError, FileNotFoundError) as e:
                self._send(400, {'error': str(e)})
            except Exception as e:
                traceback.print_exc()
                self._send(500, {'error': f'{type(e).__name__}: {e}'})
    return Handler


def serve(port=8768, data_dir=None, projects='output/annotator', analysis_dir=None, host='127.0.0.1',
          open_browser=True, browser=None, idyom_dir=None, tables='output/note_tables/notes',
          perf_idyom='output/performance_analysis/idyom'):
    app = App(data_dir, projects, analysis_dir, idyom_dir=idyom_dir, tables=tables, perf_idyom=perf_idyom)
    httpd = webutil.bind_server(ThreadingHTTPServer, host, port, make_handler(app, extra_hosts=(host,)))
    url = f'http://{host}:{port}/'
    print(f'演奏の分析: {url}  終了は Ctrl+C', flush=True)
    if open_browser:
        webutil.open_browser_later(url, browser)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
