"""公开 HTTP 入口客户端，以及用于自检的故障注入代理。

验证只经由真实套接字上的 HTTP + JSON 协议进行，不调用任何引擎内部函数：

* EngineClient 启动一个真实的 yunstep HTTP 服务并向 /api/yunstep/<动作> 发请求；
* TamperProxy 是一个本地反向代理，逐请求转发给引擎，再按指定规则篡改响应，
  用来证明每条检查确实能抓住对应的反例（而不是只在“正确实现”上空转）。
"""
import json
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from yunstep.api import Api
from yunstep.httpd import Handler, PREFIX
from yunstep.runs import Runs

PREFIX = '/api/yunstep/'


class QuietHandler(Handler):
    """验证期间关闭访问日志，其余行为与生产处理器完全一致。"""

    def log_message(self, *args):
        pass


def verification_server(host='127.0.0.1', port=0):
    """与生产同一请求处理路径，但扩大运行保留数，避免长验证中句柄过期。"""
    api = Api()
    api.desk.runs = Runs(capacity=256)
    return ThreadingHTTPServer((host, port), partial(QuietHandler, api=api))


class EngineClient:
    """真实引擎进程内服务，但所有交互都走 HTTP 线协议。"""

    def __init__(self):
        self.http = verification_server()
        self.port = self.http.server_port
        self.url = f'http://127.0.0.1:{self.port}'
        self.thread = Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        self.http.shutdown()
        self.thread.join(timeout=5)
        self.http.server_close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.stop()

    def call(self, action, payload):
        request = Request(self.url + PREFIX + action,
                          json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                          {'Content-Type': 'application/json'})
        try:
            with urlopen(request, timeout=20) as response:
                return response.status, json.loads(response.read().decode('utf-8'))
        except HTTPError as error:
            return error.code, json.loads(error.read().decode('utf-8'))


def _make_proxy_handler(upstream_url, mutators):
    class ProxyHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            length = int(self.headers['Content-Length'])
            body = self.rfile.read(length)
            action = self.path[len(PREFIX):]
            request_data = json.loads(body.decode('utf-8'))
            try:
                req = Request(upstream_url + self.path, body,
                              {'Content-Type': 'application/json'})
                with urlopen(req, timeout=20) as response:
                    status = response.status
                    payload = json.loads(response.read().decode('utf-8'))
            except HTTPError as error:
                status = error.code
                payload = json.loads(error.read().decode('utf-8'))
            for mutator in mutators:
                if mutator.applies(action, request_data):
                    status, payload = mutator.apply(action, request_data, status, payload)
            encoded = json.dumps(payload, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

    return ProxyHandler


class TamperProxy:
    """带故障注入规则的反向代理，对外接口与 EngineClient 完全一致。"""

    def __init__(self, upstream, mutators):
        self.upstream = upstream
        self.http = ThreadingHTTPServer(('127.0.0.1', 0),
                                        _make_proxy_handler(upstream.url, mutators))
        self.port = self.http.server_port
        self.url = f'http://127.0.0.1:{self.port}'
        self.thread = Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        self.http.shutdown()
        self.thread.join(timeout=5)
        self.http.server_close()

    def call(self, action, payload):
        return _post(self, action, payload)


def _post(proxy, action, payload):
    request = Request(proxy.url + PREFIX + action,
                      json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                      {'Content-Type': 'application/json'})
    try:
        with urlopen(request, timeout=20) as response:
            return response.status, json.loads(response.read().decode('utf-8'))
    except HTTPError as error:
        return error.code, json.loads(error.read().decode('utf-8'))


class Mutator:
    """applies 决定是否对该请求生效，apply 篡改 (状态码, 响应体)。"""

    def __init__(self, name, action, apply_fn, when=None):
        self.name = name
        self.action = action
        self.apply_fn = apply_fn
        self.when = when

    def applies(self, action, request_data):
        if action != self.action:
            return False
        return self.when(request_data) if self.when else True

    def apply(self, action, request_data, status, payload):
        return self.apply_fn(request_data, status, payload)
