from .budget import DEFAULT_LIMIT
from .changes import revise
from .document import parse
from .facts import fact_source
from .fingerprints import input_identity, result_identity
from .fixpoint import evaluate
from .planning import compile_program
from .receipts import replay
from .results import summary
from .runs import Runs


class Workbench:
    def __init__(self):
        self.runs = Runs()

    def compile(self, document):
        """编译一份与事实解耦的计划，可被多次执行、修订与复算复用。"""
        program, _facts = parse(document)
        return compile_program(program)

    def plan(self, document):
        return self.compile(document).describe()

    def execute(self, document, limit=DEFAULT_LIMIT):
        program, facts = parse(document)
        return self._evaluate(compile_program(program), facts, limit)

    def run_plan(self, plan, source, limit=DEFAULT_LIMIT):
        """对调用方持有的同一编译产物装载一份事实来源并发布运行。"""
        facts = fact_source(source, plan)
        return self._evaluate(plan, facts, limit)

    def run_facts(self, key, source, limit=DEFAULT_LIMIT):
        """在已发布运行的同一编译产物上装载另一套事实来源。"""
        run = self.runs.get(key)
        return self.run_plan(run.model.plan, source, limit)

    def patch(self, key, changes, limit=DEFAULT_LIMIT):
        run = self.runs.get(key)
        facts = revise(run.model.plan, run.model.facts, changes)
        return self._evaluate(run.model.plan, facts, limit)

    def recover(self, receipt, limit=DEFAULT_LIMIT):
        return self._publish(*replay(receipt, limit))

    def _evaluate(self, plan, facts, limit):
        input_hash = input_identity(plan.program, facts)
        model = evaluate(plan, facts, limit)
        return self._publish(model, input_hash, result_identity(model))

    def _publish(self, model, input_hash, result_hash):
        run = self.runs.publish(model, input_hash, result_hash)
        return {'run': run.key, 'input_hash': input_hash, 'result_hash': result_hash,
                'plan': model.plan.describe(), **summary(model)}
