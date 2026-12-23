"""The planted fault of docs/ci/first-time.json: a front that serves a paid route to anybody who doesn't pay.

    python3 front.py PORT URL

It waits until the app behind it answers URL with 402, says so in one line, and only then listens on 127.0.0.1:PORT. So a
red run shows that the app was up and asked for money, and that the check saw the content served for nothing. The app itself
is never changed: it is somebody else's in four of the rows."""
import http.server
import sys
import time
import urllib.error
import urllib.request

port, url = int(sys.argv[1]), sys.argv[2]


def status() -> int:
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return int(r.status)
    except urllib.error.HTTPError as e:
        return int(e.code)
    except OSError:
        return 0


class Front(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = b'{"content": "served without a payment"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        return None


while status() != 402:
    time.sleep(0.5)
print("planted: the app behind answered 402", flush=True)
http.server.ThreadingHTTPServer(("127.0.0.1", port), Front).serve_forever()
