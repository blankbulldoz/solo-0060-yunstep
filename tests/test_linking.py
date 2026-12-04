"""多单元链接功能的独立合约测试（仅标准库 unittest）。

覆盖：两边单元可分别核验、同名私有关系隔离、公开有序签名与贡献许可、
跨单元正递归合并收敛、换规则负环的跨单元定位、字段次序错位定位、
链接/计划/见证中的来源找回，以及与等价平铺单文档的真值/指纹一致。
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from examples.labs import propagation  # noqa: E402
from yunstep.api import Api  # noqa: E402
from yunstep.document import parse  # noqa: E402
from yunstep.errors import Problem  # noqa: E402
from yunstep.explain import explain  # noqa: E402
from yunstep.fingerprints import input_identity, result_identity  # noqa: E402
from yunstep.fixpoint import evaluate  # noqa: E402
from yunstep.linking import (LINK_FORMAT, build_link, compile_link,  # noqa: E402
                             execute_link, flatten_document,
                             link_plan_view, load_link)
from yunstep.planning import compile_program  # noqa: E402
from yunstep.units import check_unit_file, unit_contract_report  # noqa: E402
from yunstep.workbench import Workbench  # noqa: E402

UNITS = ROOT / 'examples' / 'link_units'
GOOD_PAIR = {('n0', 'n1'), ('n0', 'n2'), ('n0', 'n3'), ('n0', 'n4'),
             ('n1', 'n2'), ('n1', 'n3'), ('n1', 'n4'), ('n2', 'n3'),
             ('n2', 'n4'), ('n3', 'n4')}


def json_file(name):
    return json.loads((UNITS / name).read_text(encoding='utf-8'))


def inline_manifest(name):
    manifest = json_file(name)
    units = []
    for ref in manifest['units']:
        ref = ref if isinstance(ref, dict) else {'path': ref}
        if ref.get('format') == 'yunstep-unit:v1':
            units.append(ref)
        else:
            units.append(json_file(Path(ref['path']).name))
    manifest['units'] = units
    return manifest


def synthetic_unit(uid, relations, rules, facts=None, imports=None,
                   maintainer=None):
    return {
        'format': 'yunstep-unit:v1', 'unit': uid,
        'maintainer': {'id': f'{uid}_team', 'name': maintainer or f'{uid} 维护方'},
        'relations': relations, 'rules': rules,
        'facts': facts or {}, 'imports': imports or [],
    }


class UnitContractTests(unittest.TestCase):
    def test_two_maintainer_units_pass_separately(self):
        collector = check_unit_file(UNITS / 'collector.json')
        reachability = check_unit_file(UNITS / 'reachability.json')
        self.assertEqual(collector.uid, 'collector')
        self.assertEqual(reachability.uid, 'reachability')
        self.assertEqual(collector.maintainer_name, '采集维护方')
        self.assertEqual(reachability.maintainer_name, '可达性维护方')

        # 两个单元内部可以使用同样的私有关系名 node，但字段形状各自独立。
        self.assertEqual(collector.declarations['node'].relation.columns,
                         (('device', 'text'),))
        self.assertEqual(reachability.declarations['node'].relation.columns,
                         (('label', 'text'),))
        self.assertEqual(collector.declarations['node'].visibility, 'private')
        self.assertEqual(reachability.declarations['node'].visibility, 'private')

        link_decl = collector.declarations['link']
        self.assertEqual(link_decl.visibility, 'public')
        self.assertEqual(link_decl.relation.columns,
                         (('src', 'text'), ('dst', 'text')))
        self.assertEqual(link_decl.contributors, ('reachability',))

        report = unit_contract_report(reachability)
        self.assertTrue(all(rule['location']['line'] for rule in report['rules']))
        extend = next(r for r in report['rules'] if r['id'] == 'extend_path')
        self.assertEqual(extend['location']['line'], 73)

    def test_bad_order_unit_is_self_consistent_but_link_rejects(self):
        # 单边合约按它自己声明的导入次序仍然成立（两列同为 text）。
        record = check_unit_file(UNITS / 'reachability_bad_order.json')
        self.assertEqual(record.imports[0].columns,
                         (('dst', 'text'), ('src', 'text')))


class GoodLinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.link = load_link(UNITS / 'link_good.json')
        cls.plan = compile_link(cls.link)
        cls.model = evaluate(cls.plan)

    def test_cross_unit_positive_recursion_converges_globally(self):
        self.assertEqual(set(self.model.rows['link']), GOOD_PAIR)
        # 采集方原始链路 + 上报链路共 4 条直连，可达方闭包补出全部 10 对。
        self.assertEqual(len(self.model.rows['collector__raw_link']), 3)
        self.assertEqual(len(self.model.rows['collector__reported_link']), 1)
        # 可达性方私有派生与负条件结果。
        self.assertEqual(self.model.rows['reachability__reachable'],
                         frozenset({('n0',), ('n1',), ('n2',), ('n3',), ('n4',)}))
        self.assertEqual(self.model.rows['reachability__stale'], frozenset({('n5',)}))
        self.assertEqual(self.model.rows['collector__node'],
                         frozenset({(f'n{i}',) for i in range(5)}))
        self.assertEqual(self.model.rows['reachability__node'],
                         frozenset({(f'n{i}',) for i in range(6)}))

    def test_witness_carries_both_maintainers_original_rules(self):
        witness = self.model.witnesses['link'][('n0', 'n4')]
        self.assertEqual(witness.rule, 'reachability__extend_path')
        self.assertEqual(witness.origin.unit, 'reachability')
        self.assertEqual(witness.origin.rule_id, 'extend_path')
        self.assertEqual(witness.origin.location.line, 73)
        # 头字段位置回指声明方 collector.json 的公开签名列。
        self.assertEqual(
            [(f.name, f.location.line) for f in witness.origin.head_fields],
            [('src', 41), ('dst', 42)])

        proof = explain(self.model, 'link', ['n0', 'n4'], limit=120)
        units = {n['origin']['unit'] for n in proof['nodes'] if n.get('origin')}
        rules = {n['origin']['rule_id'] for n in proof['nodes'] if n.get('origin')}
        self.assertEqual(units, {'collector', 'reachability'})
        self.assertIn('collect_direct', rules)
        self.assertIn('collect_reported', rules)
        self.assertIn('extend_path', rules)

        stale_proof = explain(self.model, 'reachability__stale', ['n5'])
        root = stale_proof['nodes'][0]
        self.assertEqual(root['origin']['rule_id'], 'stale_mark')
        self.assertEqual(root['origin']['head_fields'][0]['location']['line'], 46)
        self.assertTrue(any(a['relation'] == 'reachability__reachable'
                            and a['relation_origin']['unit'] == 'reachability'
                            for node in stale_proof['nodes'] for a in node.get('absent', [])))

    def test_plan_view_recovers_origin_for_every_stage_rule(self):
        view = link_plan_view(self.link, self.plan)
        indexed = {entry['id']: entry['origin']
                   for stage in view['strata'] for entry in stage['rules']}
        self.assertEqual(indexed['collector__collect_direct']['rule_id'], 'collect_direct')
        self.assertEqual(indexed['collector__collect_direct']['maintainer'], '采集维护方')
        self.assertEqual(indexed['reachability__extend_path']['rule_id'], 'extend_path')
        self.assertEqual(indexed['reachability__extend_path']['location']['path'], 'rules[2]')
        self.assertEqual(len(view['link']['rule_origins']), 7)
        public = {p['name']: p for p in view['link']['public_relations']}
        self.assertEqual(public['link']['owner_unit'], 'collector')
        self.assertEqual(public['link']['contributors'], ['reachability'])

    def test_flattened_single_document_matches_truth_and_fingerprints(self):
        flat = flatten_document(self.link)
        self.assertEqual(set(flat), {'relations', 'rules', 'facts'})
        flat_program = parse(flat)  # 原入口解析
        flat_model = evaluate(compile_program(flat_program))
        self.assertEqual(result_identity(self.model), result_identity(flat_model))
        self.assertEqual(input_identity(self.link.program), input_identity(flat_program))
        for name, rows in self.model.rows.items():
            self.assertEqual(set(rows), set(flat_model.rows[name]), name)
        # 平铺文档的规则名/关系名都是合法单文档标识符。
        for rule in flat['rules']:
            self.assertRegex(rule['id'], r'^[A-Za-z_][A-Za-z_0-9]{0,47}$')
        for relation in flat['relations']:
            self.assertRegex(relation['name'], r'^[A-Za-z_][A-Za-z_0-9]{0,47}$')


class FailureDiagnosticTests(unittest.TestCase):
    def test_swapped_rule_creates_located_negative_cycle(self):
        link = load_link(UNITS / 'link_cycle.json')
        with self.assertRaises(Problem) as caught:
            compile_link(link)
        error = caught.exception
        self.assertEqual(error.code, 'negative_cycle')
        self.assertIn('examples/link_units/reachability_cycle.json:73:5', error.location)
        negative = error.details['negative_rule']
        self.assertEqual(negative['unit'], 'reachability')
        self.assertEqual(negative['rule_id'], 'extend_blocked')
        edges = [(edge['origins'][0]['rule_id'], edge['negative'])
                 for edge in error.details['cycle']]
        self.assertIn(('extend_blocked', True), edges)
        self.assertIn(('blocked_index', False), edges)
        # 绕过链接层预诊，原分层器在合并图上同样拒绝该负环。
        with self.assertRaises(Problem) as baseline:
            compile_program(link.program)
        self.assertEqual(baseline.exception.code, 'negative_cycle')

    def test_field_order_mismatch_is_separately_located(self):
        with self.assertRaises(Problem) as caught:
            load_link(UNITS / 'link_bad_order.json')
        error = caught.exception
        self.assertEqual(error.code, 'signature_order_mismatch')
        self.assertEqual(error.details['index'], 0)
        self.assertEqual([f['name'] for f in error.details['expected']], ['src', 'dst'])
        self.assertEqual([f['name'] for f in error.details['actual']], ['dst', 'src'])
        self.assertIn('reachability_bad_order.json:15:18', error.location)
        self.assertEqual(error.details['expected_field']['location']['line'], 41)
        self.assertEqual(error.details['actual_field']['location']['path'],
                         'imports[0].columns[0].name')

    def test_contribution_requires_explicit_grant(self):
        owner = synthetic_unit('owner', [
            {'name': 'node', 'role': 'input',
             'columns': [{'name': 'device', 'type': 'text'}]},
            {'name': 'shared', 'role': 'derived', 'visibility': 'public',
             'public_name': 'shared', 'contributors': [],
             'columns': [{'name': 'x', 'type': 'text'}]},
        ], [{'id': 'own_base',
             'head': {'relation': 'shared', 'terms': ['?x']},
             'body': [{'relation': 'node', 'terms': ['?x']}]}],
            facts={'node': [['a1']]})
        other = synthetic_unit('other', [
            {'name': 'node', 'role': 'input',
             'columns': [{'name': 'label', 'type': 'text'}]},
        ], [{'id': 'other_add',
             'head': {'relation': 'shared', 'terms': ['?x']},
             'body': [{'relation': 'node', 'terms': ['?x']}]}],
            facts={'node': [['b1']]},
            imports=[{'name': 'shared', 'from': 'owner',
                      'columns': [{'name': 'x', 'type': 'text'}]}])
        manifest = {'format': LINK_FORMAT, 'id': 'grant-test', 'units': [owner, other]}
        with self.assertRaises(Problem) as caught:
            build_link(manifest)
        self.assertEqual(caught.exception.code, 'contribution_denied')
        self.assertEqual(caught.exception.details['contributing_unit'], 'other')
        self.assertIn('units[1]#rules[0]', caught.exception.location)

        owner['relations'][1]['contributors'] = ['other']
        link = build_link(manifest)
        model = execute_link(link)
        self.assertEqual(model.rows['shared'], frozenset({('a1',), ('b1',)}))
        self.assertEqual(model.witnesses['shared'][('b1',)].origin.rule_id, 'other_add')


class ApiAndRegressionTests(unittest.TestCase):
    def setUp(self):
        self.api = Api()

    def test_link_http_actions(self):
        result = self.api.invoke('link-execute', {'manifest': inline_manifest('link_good.json')})
        self.assertEqual(result['link']['id'], 'telemetry-reach-good')
        self.assertEqual(len(result['run']), 32)
        page = self.api.invoke('relation', {'run': result['run'], 'relation': 'link',
                                             'size': 100})
        self.assertEqual(page['total'], 10)
        plan = self.api.invoke('link-plan', {'manifest': inline_manifest('link_good.json')})
        self.assertIn('link', plan)
        self.assertTrue(any(stage['rules'] and stage['rules'][0]['origin']
                            for stage in plan['plan']['strata']))

        bad = inline_manifest('link_bad_order.json')
        with self.assertRaises(Problem) as caught:
            self.api.invoke('link-check', {'manifest': bad})
        self.assertEqual(caught.exception.code, 'signature_order_mismatch')
        self.assertEqual(caught.exception.location,
                         'units[1]#imports[0].columns[0].name')

        cycle = inline_manifest('link_cycle.json')
        with self.assertRaises(Problem) as caught:
            self.api.invoke('link-execute', {'manifest': cycle})
        self.assertEqual(caught.exception.code, 'negative_cycle')
        self.assertEqual(caught.exception.details['negative_rule']['rule_id'],
                         'extend_blocked')

    def test_link_scenario_file_backed_locations(self):
        good = self.api.invoke('link-scenario', {'scenario': 'good'})
        self.assertEqual(good['result_hash'],
                         '4557d1b769ae94c0683edec4116a8039481babc5e1db5512216b854061dd4f3b')
        signature0 = good['link']['public_relations'][0]['signature'][0]['location']
        self.assertEqual(signature0['line'], 41)
        proof = self.api.invoke('proof', {'run': good['run'], 'relation': 'link',
                                           'row': ['n0', 'n4'], 'nodes': 120})
        root = proof['nodes'][0]
        self.assertEqual(root['origin']['rule_id'], 'extend_path')
        self.assertEqual(root['origin']['location']['line'], 73)
        self.assertTrue(root['origin']['head_fields'][0]['location']['file']
                        .endswith('collector.json'))

        with self.assertRaises(Problem) as caught:
            self.api.invoke('link-scenario', {'scenario': 'cycle'})
        self.assertEqual(caught.exception.code, 'negative_cycle')
        self.assertIn('reachability_cycle.json:73:5', caught.exception.location)

        with self.assertRaises(Problem) as caught:
            self.api.invoke('link-scenario', {'scenario': 'order'})
        self.assertEqual(caught.exception.code, 'signature_order_mismatch')
        self.assertIn('reachability_bad_order.json:15:18', caught.exception.location)

        with self.assertRaises(Problem) as caught:
            self.api.invoke('link-scenario', {'scenario': 'bogus'})
        self.assertEqual(caught.exception.code, 'invalid_input')

    def test_legacy_single_document_entry_unchanged(self):
        result = Workbench().execute(propagation())
        self.assertEqual(result['result_hash'],
                         '158201664e40ea8ce9891046e2c8254d313c0e0858016386415b54ca1c1ea3f7')
        plan = self.api.invoke('plan', {'document': propagation()})
        self.assertEqual(len(plan['relations']), 8)
        self.assertEqual(len(plan['strata']), 3)


if __name__ == '__main__':
    unittest.main(verbosity=2)
