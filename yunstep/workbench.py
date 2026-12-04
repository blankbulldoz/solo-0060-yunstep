from uuid import uuid4

from .branches import BRANCH_FORMAT, verify_handover
from .budget import DEFAULT_LIMIT
from .changes import revise
from .document import parse
from .fingerprints import input_identity, result_identity
from .fixpoint import evaluate
from .planning import compile_program
from .receipts import replay
from .results import summary
from .runs import HandoverStore, Run, Runs


def run_view(run):
    return {'run': run.key, 'input_hash': run.input_hash, 'result_hash': run.result_hash,
            'plan': run.model.plan.describe(), **summary(run.model)}


class Workbench:
    def __init__(self):
        self.runs = Runs()
        self.handovers = HandoverStore()

    def plan(self, document):
        return compile_program(parse(document)).describe()

    def execute(self, document, limit=DEFAULT_LIMIT):
        return self._evaluate(compile_program(parse(document)), limit)

    def patch(self, key, changes, limit=DEFAULT_LIMIT):
        return self._evaluate(revise(self.get_run(key).model.plan, changes), limit)

    def recover(self, receipt, limit=DEFAULT_LIMIT):
        return self._publish(*replay(receipt, limit))

    def get_run(self, key):
        """普通运行索引与已登记的分支交接批次运行统一按句柄解析。"""
        run = self.handovers.find(key)
        if run is not None:
            return run
        return self.runs.get(key)

    def recover_handover(self, pack, quota=None):
        # 先整批复算与核验；任何一步失败都不会执行下面的登记。
        verification = verify_handover(pack, quota)
        batch_id = uuid4().hex
        node_runs = [(nid, Run(uuid4().hex, verification.nodes[nid].model,
                               verification.nodes[nid].input_hash,
                               verification.nodes[nid].result_hash))
                     for nid in verification.order]
        self.handovers.add(batch_id, node_runs)
        runs_by_node = dict(node_runs)

        tree = []
        for nid in verification.order:
            node = verification.nodes[nid]
            view = run_view(runs_by_node[nid])
            view.update({
                'id': nid,
                'parent': node.parent,
                'branch': node.branch,
                'label': node.label,
                'changes': node.changes,
                'candidate_work': node.work,
            })
            tree.append(view)

        return {
            'ok': True,
            'format': BRANCH_FORMAT,
            'batch': batch_id,
            'quota': verification.quota,
            'work': verification.total_work,
            'steps_total': len(verification.order) - 1,
            'nodes_total': len(verification.order),
            'common_prefix': verification.common_prefix,
            'branches': pack.get('branches', []),
            'tree': tree,
            'content_groups': verification.content_groups,
            'convergence': verification.convergence,
        }

    def _evaluate(self, plan, limit):
        input_hash = input_identity(plan.program)
        model = evaluate(plan, limit)
        return self._publish(model, input_hash, result_identity(model))

    def _publish(self, model, input_hash, result_hash):
        return run_view(self.runs.publish(model, input_hash, result_hash))
