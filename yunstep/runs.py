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

    def find(self, key):
        with self._lock:
            return self._runs.get(key)

    def __len__(self):
        with self._lock:
            return len(self._runs)


class HandoverStore:
    """整批复算通过后登记的分支交接批次。

    批次内每个步骤都是一条可被既有 relation/proof/probe/compare 入口读取的
    完整运行；批次之间按最近保留淘汰，不占用 v1 单运行索引的 8 条配额。
    """

    def __init__(self, capacity=8):
        self._capacity = capacity
        self._batches = OrderedDict()
        self._by_key = {}
        self._lock = Lock()

    def add(self, batch_id, node_runs):
        batch = OrderedDict(node_runs)
        with self._lock:
            self._batches[batch_id] = batch
            for run in batch.values():
                self._by_key[run.key] = run
            while len(self._batches) > self._capacity:
                _, expired = self._batches.popitem(last=False)
                for run in expired.values():
                    self._by_key.pop(run.key, None)
        return batch

    def find(self, key):
        with self._lock:
            return self._by_key.get(key)

    def batch(self, batch_id):
        with self._lock:
            return self._batches.get(batch_id)

    def __len__(self):
        with self._lock:
            return len(self._batches)
