from .budget import DEFAULT_LIMIT
from .batch import DEFAULT_PROOF_MATCH_CAP, DEFAULT_PROOF_NODES, run_batch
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

    def batch(self, document, targets, limit=DEFAULT_LIMIT,
              proof_nodes=DEFAULT_PROOF_NODES, proof_match_cap=DEFAULT_PROOF_MATCH_CAP):
        outcome = run_batch(document, targets, limit, proof_nodes, proof_match_cap)
        if outcome.completed:
            run = self.runs.publish(outcome.model, outcome.scope_input_hash,
                                     result_identity(outcome.model))
            outcome.payload['run'] = run.key
            outcome.payload['scope_input_hash'] = outcome.scope_input_hash
            outcome.payload['scope_result_hash'] = result_identity(outcome.model)
        return outcome.payload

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
