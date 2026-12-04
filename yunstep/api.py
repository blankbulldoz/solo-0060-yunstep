from .budget import DEFAULT_LIMIT
from .differences import compare
from .errors import Problem
from .explain import explain
from .receipts import issue
from .results import inspected_row, page, probe
from .supports import DEFAULT_SUPPORT_LIMIT, enumerate_supports, support_comparison
from .validation import shape
from .workbench import Workbench


class Api:
    def __init__(self):
        self.desk = Workbench()
        self.entries = {
            'plan': (self._plan, ('document',), ()),
            'execute': (self._execute, ('document',), ('limit',)),
            'relation': (self._relation, ('run', 'relation'), ('offset', 'size')),
            'probe': (self._probe, ('run', 'relation', 'row'), ()),
            'proof': (self._proof, ('run', 'relation', 'row'), ('nodes',)),
            'patch': (self._patch, ('run', 'changes'), ('limit',)),
            'compare': (self._compare, ('left', 'right', 'relation'), ('maximum',)),
            'supports': (self._supports, ('run', 'relation', 'row'), ('support_limit',)),
            'support_compare': (self._support_compare, ('left', 'right', 'relation'),
                                ('maximum', 'support_limit')),
            'receipt': (self._receipt, ('run',), ()),
            'replay': (self._replay, ('receipt',), ('limit',)),
        }

    def invoke(self, action, data):
        entry = self.entries.get(action)
        if entry is None:
            raise Problem('unknown_route', '没有此计算入口', '', 404)
        handler, required, optional = entry
        return handler(shape(data, required, 'request', optional))

    def _run(self, value):
        return self.desk.runs.get(identifier_or_run(value))

    def _plan(self, data):
        return self.desk.plan(data['document'])

    def _execute(self, data):
        return self.desk.execute(data['document'], data.get('limit', DEFAULT_LIMIT))

    def _relation(self, data):
        return page(self._run(data['run']).model, data['relation'], data.get('offset', 0), data.get('size', 40))

    def _probe(self, data):
        return probe(self._run(data['run']).model, data['relation'], data['row'])

    def _proof(self, data):
        return explain(self._run(data['run']).model, data['relation'], data['row'], data.get('nodes', 60))

    def _patch(self, data):
        return self.desk.patch(identifier_or_run(data['run']), data['changes'], data.get('limit', DEFAULT_LIMIT))

    def _compare(self, data):
        return compare(self._run(data['left']).model, self._run(data['right']).model,
                       data['relation'], data.get('maximum', 100))

    def _supports(self, data):
        model = self._run(data['run']).model
        value = inspected_row(model, data['relation'], data['row'])
        return enumerate_supports(model, data['relation'], value,
                                  data.get('support_limit', DEFAULT_SUPPORT_LIMIT))

    def _support_compare(self, data):
        return support_comparison(self._run(data['left']).model, self._run(data['right']).model,
                                  data['relation'], data.get('maximum', 100),
                                  data.get('support_limit', DEFAULT_SUPPORT_LIMIT))

    def _receipt(self, data):
        run = self._run(data['run'])
        return issue(run.model, run.input_hash, run.result_hash)

    def _replay(self, data):
        return self.desk.recover(data['receipt'], data.get('limit', DEFAULT_LIMIT))


def identifier_or_run(value):
    if not isinstance(value, str) or len(value) != 32 or set(value) - set('0123456789abcdef'):
        raise Problem('invalid_input', '运行编号须为 32 位小写十六进制', 'run')
    return value
