"""ローカル専用の Web サーバー(annotator・viewer)の共通処理

- host_allowed: Host ヘッダの検査(DNS リバインディング対策)。攻撃者のページ(evil.example)の名前を 127.0.0.1 に
  向け直されると、ブラウザはそのページからこのサーバーへの要求を許してしまう。そのとき Host ヘッダは
  evil.example のままなので、ここで弾く。IP アドレスそのものの Host は名前の向け直しでは作れないので通す
- bind_server: サーバーを作る。ポートが使用中なら案内を出して終わる
- open_browser_later: 起動の少し後にブラウザで開く
"""
import errno
import ipaddress
import re
import sys
import threading
import webbrowser

LOOPBACK_NAMES = {'localhost', '127.0.0.1', '::1'}
HOST_ERROR = 'このサーバーは localhost からのアクセスだけを受け付けます(Host ヘッダが不正です)'


def _host_name(host_header):
    """Host ヘッダからポートと角括弧を除いた名前(小文字、末尾の . なし)。解釈できなければ None"""
    h = (host_header or '').strip().lower()
    if not h:
        return None
    if h.startswith('['):  # [::1]:8765
        end = h.find(']')
        if end < 0 or (h[end + 1:] and not re.fullmatch(r':\d+', h[end + 1:])):
            return None
        return h[1:end] or None
    if h.count(':') == 1:  # localhost:8765
        h, port = h.split(':')
        if not port.isdigit():
            return None
    elif ':' in h:  # 角括弧なしの IPv6 は Host ヘッダとして不正
        return None
    return h.rstrip('.') or None


def _is_ip(name):
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


def host_allowed(host_header, extra_hosts=()):
    """Host ヘッダが localhost・IP アドレス・extra_hosts(ポート付き可)のどれかなら True"""
    name = _host_name(host_header)
    if name is None:
        return False
    allowed = set(LOOPBACK_NAMES)
    for h in extra_hosts:
        n = _host_name(h) if h else None
        if n:
            allowed.add(n)
    return name in allowed or _is_ip(name)


def bind_server(server_class, host, port, handler):
    """サーバーを作る。ポートが使用中なら、案内を出して終わる(Traceback は出さない)"""
    try:
        return server_class((host, port), handler)
    except OSError as e:
        if e.errno == errno.EADDRINUSE:
            sys.exit(f'ポート {port} は使用中です。--port で別のポートを指定してください')
        raise


def open_browser_later(url, browser=None, delay=1.0):
    """delay 秒後にブラウザで url を開く(裏のスレッドで)。browser が webbrowser に知られていなければ、
    警告を出して既定のブラウザで開く"""
    def run():
        b = None
        if browser:
            try:
                b = webbrowser.get(browser)
            except webbrowser.Error:
                print(f'警告: ブラウザ {browser!r} が見つかりません。既定のブラウザで開きます', file=sys.stderr, flush=True)
        (b or webbrowser).open(url)
    t = threading.Timer(delay, run)
    t.daemon = True
    t.start()
    return t
