from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .api import Api
from .assets import read_asset
from .errors import Problem
from .fingerprints import canonical
from .protocol import read_json

PREFIX = '/api/yunstep/'


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, api, **kwargs):
        self.api = api
        super().__init__(*args, **kwargs)

    def setup(self):
        self.request.settimeout(15)
        super().setup()

    def _send(self, status, body, media):
        self.send_response(status)
        self.send_header('Content-Type', media + '; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(body)

    def _error(self, problem):
        self._send(problem.status, canonical(problem.payload()), 'application/json')

    def do_GET(self):
        asset = read_asset(urlsplit(self.path).path)
        if asset is None:
            self._error(Problem('unknown_route', '没有此页面', '', 404))
            return
        body, media = asset
        self._send(200, body, media)

    def do_POST(self):
        try:
            path = urlsplit(self.path).path
            if not path.startswith(PREFIX):
                raise Problem('unknown_route', '没有此计算入口', '', 404)
            result = self.api.invoke(path[len(PREFIX):], read_json(self.headers, self.rfile))
        except Problem as problem:
            self._error(problem)
            return
        self._send(200, canonical(result), 'application/json')


def server(host, port):
    return ThreadingHTTPServer((host, port), partial(Handler, api=Api()))
