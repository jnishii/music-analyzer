"""開発管理アプリのサーバー(ブラウザで開く。T45・T46)

docs/ の Markdown と CLAUDE.md を読んで、全体・次の作業の候補・タスク・手法と評価・食い違いの検査・文書を並べる。
文書が正本で、このアプリは文書を書かない。文書の読み取りは sources.py、画面の中身は dashboard.py。
書くのは次の作業の候補への印と質問(docs/development/triage.json。triage.py)だけ。

起動: python3 scripts/dev/dev_app.py [--port 8769]
API(すべて GET)
  /api/overview              全体(アプリごとの機能の数・主な数字・最後に完了したタスク・未着手のタスク・最近のコミット)
  /api/candidates            次の作業の候補(安定した ID 付き)
  /api/tasks                 工程表の表
  /api/task?id=T41           タスクの節(HTML)
  /api/methods               手法と評価(概要の 4 の節)と、TEST を使った記録
  /api/checks                食い違いの検査
  /api/docs                  読める文書の一覧
  /api/doc?path=docs/x.md    文書(HTML)。docs/ の Markdown と CLAUDE.md・README.md だけ
API(POST)
  /api/triage                候補への印と質問 {op: mark | ask | unask, id, mark, reason, text, qid, base_mtime, overwrite}。
                             返すのは /api/candidates と同じ。読み込んだ後に別の所で書かれていれば 409(music_io/files.py の約束)
安全: Host ヘッダが localhost・IP 以外の要求は 403(music_io/webutil.py)。外部に公開しない(127.0.0.1 で待ち受ける)前提。
"""
import json
import mimetypes
import os
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from music_io import files, webutil

from dev_dashboard.dashboard import Dashboard

STATIC = os.path.abspath(os.path.join(os.path.dirname(__file__), 'static'))


def get_routes(app):
    """GET の API: パス -> (問い合わせの辞書 -> 返す値)"""
    return {
        '/api/overview': lambda q: app.overview(),
        '/api/candidates': lambda q: app.candidates(),
        '/api/tasks': lambda q: app.tasks(),
        '/api/task': lambda q: app.task(q.get('id', '')),
        '/api/methods': lambda q: app.methods(),
        '/api/checks': lambda q: app.checks(),
        '/api/docs': lambda q: app.docs(),
        '/api/doc': lambda q: app.doc(q.get('path', '')),
    }


def post_routes(app):
    """POST の API: パス -> (本文の辞書 -> 返す値)"""
    return {
        '/api/triage': app.triage,
    }


def make_handler(app, extra_hosts=()):
    GET, POST = get_routes(app), post_routes(app)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send(self, code, body, ctype='application/json; charset=utf-8'):
            if isinstance(body, (dict, list)):
                body = json.dumps(body, ensure_ascii=False).encode('utf-8')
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

        def _call(self, fn, arg):
            try:
                self._send(200, fn(arg))
            except files.FileExists as e:
                self._send(409, e.to_json())
            except PermissionError as e:
                self._send(403, {'error': str(e)})
            except (FileNotFoundError, KeyError) as e:
                self._send(404, {'error': str(e).strip("'")})
            except (ValueError, TypeError) as e:
                self._send(400, {'error': str(e)})
            except Exception as e:
                traceback.print_exc()
                self._send(500, {'error': f'{type(e).__name__}: {e}'})

        def do_GET(self):
            if not self._host_ok():
                return
            u = urllib.parse.urlparse(self.path)
            q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
            if u.path in GET:
                return self._call(GET[u.path], q)
            if u.path.startswith('/api/'):
                return self._send(404, {'error': 'not found'})
            rel = urllib.parse.unquote(u.path).strip('/') or 'index.html'
            f = os.path.normpath(os.path.join(STATIC, rel))
            if not f.startswith(STATIC + os.sep) or not os.path.isfile(f):
                return self._send(404, {'error': 'not found'})
            ctype = mimetypes.guess_type(f)[0] or 'application/octet-stream'
            if ctype.startswith('text/') or ctype.endswith('javascript'):
                ctype += '; charset=utf-8'
            with open(f, 'rb') as fh:
                self._send(200, fh.read(), ctype)

        def do_POST(self):
            if not self._host_ok():
                return
            u = urllib.parse.urlparse(self.path)
            if u.path not in POST:
                return self._send(404, {'error': 'not found'})
            try:
                n = int(self.headers.get('Content-Length') or 0)
                body = json.loads(self.rfile.read(n) if n else b'{}')
                if not isinstance(body, dict):
                    raise ValueError('要求の形が違います')
            except ValueError as e:
                return self._send(400, {'error': str(e)})
            self._call(POST[u.path], body)
    return Handler


def serve(port=8769, host='127.0.0.1', open_browser=True, browser=None, root=None):
    app = Dashboard(root)
    httpd = webutil.bind_server(ThreadingHTTPServer, host, port, make_handler(app, extra_hosts=(host,)))
    url = f'http://{host}:{port}/'
    print(f'開発管理: {url}  (文書: {app.root})  終了は Ctrl+C', flush=True)
    if open_browser:
        webutil.open_browser_later(url, browser)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
