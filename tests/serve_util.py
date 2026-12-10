"""テストで使う HTTP サーバーの共通の部品(テストとしては集められない名前)"""
import threading

# serve_forever の既定(0.5 秒)だと、止めるたびにその分を待つ(T60。pytest 全体 66 -> 12 秒)
POLL_INTERVAL = 0.01


def serve_in_thread(httpd):
    """httpd を別のスレッドで動かし、そのスレッドを返す"""
    th = threading.Thread(target=httpd.serve_forever, kwargs={'poll_interval': POLL_INTERVAL}, daemon=True)
    th.start()
    return th
