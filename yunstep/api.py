from .branches import BRANCH_FORMAT, DEFAULT_PACK_QUOTA, build_handover, demo_spec
from .budget import DEFAULT_LIMIT
from .differences import compare
from .errors import Problem
from .explain import explain
from .receipts import issue
from .results import page, probe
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
            'receipt': (self._receipt, ('run',), ()),
            'replay': (self._replay, ('receipt',), ('limit',)),
            'handover': (self._handover, (), ('document', 'branches', 'quota', 'demo')),
            'handover-replay': (self._handover_replay, ('pack',), ('quota',)),
            # 语义别名，便于按“分支凭证”称呼调用同一构造/复算入口。
            'branch-pack': (self._handover, (), ('document', 'branches', 'quota', 'demo')),
            'branch-replay': (self._handover_replay, ('pack',), ('quota',)),
        }

    def invoke(self, action, data):
        entry = self.entries.get(action)
        if entry is None:
            raise Problem('unknown_route', '没有此计算入口', '', 404)
        handler, required, optional = entry
        return handler(shape(data, required, 'request', optional))

    def _run(self, value):
        return self.desk.get_run(identifier_or_run(value))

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

    def _receipt(self, data):
        run = self._run(data['run'])
        return issue(run.model, run.input_hash, run.result_hash)

    def _replay(self, data):
        receipt = data['receipt']
        # 旧入口兼容新凭证：v2 分支交接包走整批原子复算，v1 仍走单次复算。
        if isinstance(receipt, dict) and receipt.get('format') == BRANCH_FORMAT:
            return self.desk.recover_handover(receipt, data.get('limit'))
        return self.desk.recover(receipt, data.get('limit', DEFAULT_LIMIT))

    def _handover(self, data):
        if data.get('demo'):
            spec = demo_spec()
            return build_handover(spec['document'], spec['branches'], spec['quota'])
        document = data.get('document')
        if document is None:
            raise Problem('invalid_input', '构造交接包需要 document 与 branches，或使用 {"demo": true}',
                          'request', 422)
        return build_handover(document, data.get('branches'),
                              data.get('quota', DEFAULT_PACK_QUOTA))

    def _handover_replay(self, data):
        return self.desk.recover_handover(data['pack'], data.get('quota'))


def identifier_or_run(value):
    if not isinstance(value, str) or len(value) != 32 or set(value) - set('0123456789abcdef'):
        raise Problem('invalid_input', '运行编号须为 32 位小写十六进制', 'run')
    return value
