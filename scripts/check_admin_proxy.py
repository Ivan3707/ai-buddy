"""On an isolated Docker network, run this script with --serve as backend,
then start nginx as web and run this script without arguments on that network.
"""
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen


class SlowBackend(BaseHTTPRequestHandler):
    def do_GET(self):
        time.sleep(17)
        self.send_response(204)
        self.end_headers()

    do_POST = do_GET


def probe(case):
    method, path, expected = case
    try:
        with urlopen(Request("http://web/api/" + path, method=method), timeout=25) as response:
            status = response.status
    except HTTPError as exc:
        status = exc.code
    print(path, status)
    return status == expected


if __name__ == "__main__":
    if "--serve" in sys.argv:
        ThreadingHTTPServer(("0.0.0.0", 8080), SlowBackend).serve_forever()
    with ThreadPoolExecutor() as pool:
        results = list(pool.map(probe, [
            ("GET", "admin/kb/gaps", 204), ("GET", "admin/kb/lint", 204),
            ("POST", "admin/kb/reload", 204), ("POST", "admin/llm/ping", 204),
            ("GET", "admin/access", 504), ("GET", "kb/lint", 504),
        ]))
    sys.exit(0 if all(results) else 1)
