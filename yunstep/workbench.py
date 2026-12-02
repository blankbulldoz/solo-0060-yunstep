from .budget import DEFAULT_LIMIT
from .changes import revise
from .document import parse
from .fingerprints import input_identity, result_identity
from .fixpoint import evaluate
from .planning import compile_program
from .receipts import replay
from .results import summary
from .runs import Runs


class Workbench:
    def __init__(self):
        self.runs = Runs()

    def plan(self, document):
        return compile_program(parse(document)).describe()

    def execute(self, document, limit=DEFAULT_LIMIT):
        return self._evaluate(compile_program(parse(document)), limit)

    def patch(self, key, changes, limit=DEFAULT_LIMIT):
        return self._evaluate(revise(self.runs.get(key).model.plan, changes), limit)

    def recover(self, receipt, limit=DEFAULT_LIMIT):
        return self._publish(*replay(receipt, limit))

    def _evaluate(self, plan, limit):
        input_hash = input_identity(plan.program)
        model = evaluate(plan, limit)
        return self._publish(model, input_hash, result_identity(model))

    def _publish(self, model, input_hash, result_hash):
        run = self.runs.publish(model, input_hash, result_hash)
        return {'run': run.key, 'input_hash': input_hash, 'result_hash': result_hash, 'plan': model.plan.describe(), **summary(model)}
