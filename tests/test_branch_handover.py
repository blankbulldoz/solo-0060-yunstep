"""v2 分支交接凭证的进程内不变量测试（仅标准库）。

HTTP 端到端流程由 ``python3 -m examples.branches all`` 覆盖；这里固定
封包语义、原子性、父链核验、批内冲突、总额度与同内容分步定位。
"""
import copy
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from yunstep.branches import (  # noqa: E402
    BRANCH_FORMAT,
    build_handover,
    demo_spec,
    verify_handover,
)
from yunstep.errors import Problem  # noqa: E402
from yunstep.workbench import Workbench  # noqa: E402


def demo_pack():
    spec = demo_spec()
    return build_handover(spec['document'], spec['branches'], spec['quota'])


class BranchHandoverTests(unittest.TestCase):
    def setUp(self):
        self.pack = demo_pack()

    def test_pack_shape_and_demo_story(self):
        self.assertEqual(self.pack['format'], BRANCH_FORMAT)
        self.assertEqual(self.pack['base']['format'], 'yunstep-receipt:v1')
        self.assertEqual([s['id'] for s in self.pack['steps']], ['a1', 'a2', 'b1', 'b2'])
        by_id = {s['id']: s for s in self.pack['steps']}
        self.assertEqual(by_id['a1']['parent'], 'base')
        self.assertEqual(by_id['a2']['parent'], 'a1')
        self.assertEqual(by_id['b1']['parent'], 'base')
        self.assertEqual(by_id['b2']['parent'], 'b1')
        # 每一步只携带实际变更，不携带整份文档
        self.assertTrue(all('document' not in s for s in self.pack['steps']))
        self.assertEqual(by_id['a1']['changes'][0]['row'], ['hub', 'sync'])
        self.assertEqual(by_id['b1']['changes'][0]['row'], ['hub', 'cold'])

    def test_full_verification_and_convergence(self):
        verification = verify_handover(self.pack)
        self.assertEqual(verification.order, ['base', 'a1', 'a2', 'b1', 'b2'])
        self.assertEqual(verification.common_prefix, ['base'])
        self.assertEqual(verification.total_work, 3304)
        self.assertEqual(verification.total_work,
                         sum(node.work for node in verification.nodes.values()))
        base, a1, a2, b1, b2 = (verification.nodes[i] for i in verification.order)
        self.assertNotEqual(a1.result_hash, b1.result_hash)
        self.assertNotEqual(a1.result_hash, base.result_hash)
        self.assertNotEqual(b1.result_hash, base.result_hash)
        self.assertEqual(a2.input_hash, base.input_hash)
        self.assertEqual(a2.result_hash, base.result_hash)
        self.assertEqual(b2.input_hash, base.input_hash)
        self.assertEqual(b2.result_hash, base.result_hash)
        conv = verification.convergence[0]
        self.assertFalse(conv['intermediate_identical'])
        self.assertTrue(conv['final_content_identical'])
        self.assertTrue(conv['final_equals_base'])
        dup = next(g for g in verification.content_groups if g['identical'])
        self.assertEqual([m['id'] for m in dup['nodes']], ['base', 'a2', 'b2'])

    def test_workbench_publishes_batch_together_with_distinct_runs(self):
        desk = Workbench()
        report = desk.recover_handover(copy.deepcopy(self.pack))
        self.assertTrue(report['ok'])
        runs = {n['id']: n['run'] for n in report['tree']}
        self.assertEqual(len(set(runs.values())), 5)
        self.assertEqual(len(desk.handovers), 1)
        self.assertEqual(len(desk.runs), 0)  # 不占用 v1 单运行索引
        for node_id, key in runs.items():
            self.assertIsNotNone(desk.get_run(key))
            self.assertIsNotNone(desk.get_run(key).model.rows)
        # 同内容终点三步是三个可分别读取的运行
        for node_id in ('base', 'a2', 'b2'):
            model = desk.get_run(runs[node_id]).model
            self.assertEqual(len(model.rows['emits']), 8)

    def test_wrong_parent_pointer_rejected_at_step(self):
        bad = copy.deepcopy(self.pack)
        next(s for s in bad['steps'] if s['id'] == 'b2')['parent'] = 'a1'
        desk = Workbench()
        with self.assertRaises(Problem) as ctx:
            desk.recover_handover(bad)
        self.assertEqual(ctx.exception.code, 'parent_mismatch')
        self.assertEqual(ctx.exception.details['step'], 'b2')
        self.assertEqual(len(desk.handovers), 0)
        self.assertEqual(len(desk.runs), 0)

    def test_wrong_parent_relinked_still_hits_payload_conflict(self):
        bad = copy.deepcopy(self.pack)
        b2 = next(s for s in bad['steps'] if s['id'] == 'b2')
        a1 = next(s for s in bad['steps'] if s['id'] == 'a1')
        b2['parent'] = 'a1'
        b2['parent_input_hash'] = a1['input_hash']
        with self.assertRaises(Problem) as ctx:
            verify_handover(bad)
        # b2 的 remove(hub,cold) 在 a1 父事实中不存在
        self.assertEqual(ctx.exception.code, 'fact_conflict')
        self.assertEqual(ctx.exception.details['step'], 'b2')

    def test_in_batch_conflicts_are_attributed(self):
        cases = [
            ([{'op': 'remove', 'relation': 'source', 'row': ['hub', 'sync']},
              {'op': 'remove', 'relation': 'source', 'row': ['hub', 'sync']}],
             'invalid_input', 'a1'),
            ([{'op': 'add', 'relation': 'source', 'row': ['hub', 'timing']}],
             'fact_conflict', 'a1'),
        ]
        for changes, code, step in cases:
            bad = copy.deepcopy(self.pack)
            next(s for s in bad['steps'] if s['id'] == 'a1')['changes'] = changes
            with self.assertRaises(Problem) as ctx:
                Workbench().recover_handover(bad)
            self.assertEqual(ctx.exception.code, code)
            self.assertEqual(ctx.exception.details['step'], step)

    def test_total_quota_is_shared_and_attributed(self):
        bad = copy.deepcopy(self.pack)
        bad['quota'] = 700  # 基础用 605，a1 途中耗尽
        with self.assertRaises(Problem) as ctx:
            verify_handover(bad)
        self.assertEqual(ctx.exception.code, 'work_limit')
        self.assertEqual(ctx.exception.details['step'], 'a1')

        bad = copy.deepcopy(self.pack)
        bad['quota'] = 100
        with self.assertRaises(Problem) as ctx:
            verify_handover(bad)
        self.assertEqual(ctx.exception.details['step'], 'base')

        # 额度恰好等于总工作量也必须通过（计量是先判上限再扣费）
        exact = copy.deepcopy(self.pack)
        exact['quota'] = 3304
        self.assertEqual(verify_handover(exact).total_work, 3304)

    def test_fingerprint_tamper_fails_late_step_and_publishes_nothing(self):
        bad = copy.deepcopy(self.pack)
        next(s for s in bad['steps'] if s['id'] == 'a2')['result_hash'] = '0' * 64
        desk = Workbench()
        with self.assertRaises(Problem) as ctx:
            desk.recover_handover(bad)
        self.assertEqual(ctx.exception.code, 'step_result_mismatch')
        self.assertEqual(ctx.exception.details['step'], 'a2')
        self.assertEqual(len(desk.handovers), 0)

    def test_shared_prefix_step_evaluated_once(self):
        spec = demo_spec()
        same = [{'op': 'add', 'relation': 'path', 'row': ['hub', 'valley']}]
        pack = build_handover(spec['document'], [
            {'id': 'shared-lane', 'steps': [
                {'id': 'c1', 'label': '两条分支共同的前置修订', 'changes': same}]},
            {'id': 'left-lane', 'steps': [
                {'id': 'l1', 'parent': 'c1', 'label': '左支从共同步骤继续',
                 'changes': [{'op': 'remove', 'relation': 'path', 'row': ['hub', 'valley']}]}]},
            {'id': 'right-lane', 'steps': [
                {'id': 'r1', 'parent': 'c1', 'label': '右支从共同步骤继续',
                 'changes': [{'op': 'remove', 'relation': 'path', 'row': ['hub', 'valley']}]}]},
        ], quota=50000)
        verification = verify_handover(pack)
        # c1 只出现一次、只计算一次；l1/r1 内容相同但标识与运行位置不同
        self.assertEqual(verification.order.count('c1'), 1)
        self.assertEqual(verification.nodes['l1'].result_hash,
                         verification.nodes['r1'].result_hash)
        report = Workbench().recover_handover(pack)
        runs = {n['id']: n['run'] for n in report['tree']}
        self.assertNotEqual(runs['l1'], runs['r1'])
        # l1/r1 都把 c1 新增的边撤掉，终点内容回到 base；三者同内容但位置独立
        group = next(g for g in report['content_groups']
                     if {m['id'] for m in g['nodes']} >= {'l1', 'r1'})
        self.assertEqual({m['id'] for m in group['nodes']}, {'base', 'l1', 'r1'})
        self.assertTrue(group['identical'])

    def test_v1_receipt_still_replays_single(self):
        from yunstep.document import parse
        from yunstep.fingerprints import canonical, input_identity, result_identity
        from yunstep.fixpoint import evaluate
        from yunstep.planning import compile_program
        from yunstep.receipts import issue, replay

        doc = demo_spec()['document']
        plan = compile_program(parse(doc))
        model = evaluate(plan)
        token = issue(model, input_identity(plan.program), result_identity(model))
        self.assertEqual(token['format'], 'yunstep-receipt:v1')
        # 凭证经 HTTP/文件边界后是纯 JSON（元组行变为数组行）
        wire = json.loads(canonical(token).decode('utf-8'))
        replayed, _, _ = replay(wire, 800000)
        self.assertEqual(result_identity(replayed), token['result_hash'])
        with self.assertRaises(Problem) as ctx:
            replay({**wire, 'result_hash': '0' * 64}, 800000)
        self.assertEqual(ctx.exception.code, 'result_mismatch')


if __name__ == '__main__':
    unittest.main()
