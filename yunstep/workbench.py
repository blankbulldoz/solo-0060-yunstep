from .budget import DEFAULT_LIMIT
from .document import parse
from .fingerprints import input_identity, result_identity
from .fixpoint import evaluate
from .planning import compile_program
from .receipts import replay
from .results import summary
from .revision import revise_run
from .runs import Runs


class Workbench:
    def __init__(self):
        self.runs = Runs()

    def plan(self, document):
        return compile_program(parse(document)).describe()

    def execute(self, document, limit=DEFAULT_LIMIT):
        return self._evaluate(compile_program(parse(document)), limit)

    def patch(self, key, changes, limit=DEFAULT_LIMIT):
        # 预算在发布前耗尽会直接抛出，旧运行保持原样、仍可独立查看。
        previous = self.runs.get(key)
        model = revise_run(previous, changes, limit)
        return self._publish(model, input_identity(model.plan.program), result_identity(model),
                             previous.model.work)

    def recover(self, receipt, limit=DEFAULT_LIMIT):
        return self._publish(*replay(receipt, limit))

    def _evaluate(self, plan, limit):
        input_hash = input_identity(plan.program)
        model = evaluate(plan, limit)
        return self._publish(model, input_hash, result_identity(model))

    def _publish(self, model, input_hash, result_hash, baseline_work=None):
        run = self.runs.publish(model, input_hash, result_hash)
        payload = {'run': run.key, 'input_hash': input_hash, 'result_hash': result_hash,
                   'plan': model.plan.describe(), **summary(model)}
        if baseline_work is not None:
            payload['baseline_work'] = baseline_work
        return payload
