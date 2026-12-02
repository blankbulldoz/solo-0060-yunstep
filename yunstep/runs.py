from collections import OrderedDict
from dataclasses import dataclass
from threading import Lock
from uuid import uuid4

from .errors import Problem
from .fixpoint import Model


@dataclass(frozen=True)
class Run:
    key: str
    model: Model
    input_hash: str
    result_hash: str


class Runs:
    def __init__(self, capacity=8):
        self._capacity = capacity
        self._runs = OrderedDict()
        self._lock = Lock()

    def publish(self, model, input_hash, result_hash):
        run = Run(uuid4().hex, model, input_hash, result_hash)
        with self._lock:
            self._runs[run.key] = run
            if len(self._runs) > self._capacity:
                self._runs.popitem(last=False)
        return run

    def get(self, key):
        with self._lock:
            run = self._runs.get(key)
        if run is None:
            raise Problem('unknown_run', '运行已过期或不存在，可由下载的凭证复算', 'run', 404)
        return run
