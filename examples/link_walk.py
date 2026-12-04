"""多单元链接工作台示例：分别核验两边合约并演示三类关键情形。

运行（在仓库根目录）::

    python3 -m examples.link_walk contracts   # 分别检查采集、可达性两个单元合约
    python3 -m examples.link_walk good        # 跨单元正递归 + 见证来源 + 平铺核对
    python3 -m examples.link_walk cycle       # 换一条规则后组合出负环
    python3 -m examples.link_walk order       # 字段次序不合的导入如何定位
    python3 -m examples.link_walk all         # 依次执行全部断言并打印证据

脚本像 ``examples.desk_walk`` 一样在临时环回端口启动真实 HTTP 服务，
链接动作走 ``/api/yunstep/link-*``；文件级行列定位则通过
``yunstep.linking.load_link`` 的磁盘加载路径取得。
"""
import argparse
import json
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from yunstep.errors import Problem
from yunstep.explain import explain
from yunstep.fingerprints import result_identity
from yunstep.httpd import server
from yunstep.linking import (compile_link, execute_link, flatten_document,
                             load_link)
from yunstep.units import check_unit_file, unit_contract_report

UNITS_DIR = Path(__file__).resolve().parent / 'link_units'
MANIFESTS = {
    'good': UNITS_DIR / 'link_good.json',
    'cycle': UNITS_DIR / 'link_cycle.json',
    'order': UNITS_DIR / 'link_bad_order.json',
}
UNIT_FILES = {'collector': UNITS_DIR / 'collector.json',
              'reachability': UNITS_DIR / 'reachability.json'}


class LinkDesk:
    def __init__(self, port):
        self.url = f'http://127.0.0.1:{port}'

    def call(self, action, **data):
        request = Request(f'{self.url}/api/yunstep/{action}', json.dumps(data).encode(),
                         {'Content-Type': 'application/json'})
        with urlopen(request, timeout=10) as response:
            return json.load(response)

    def expect(self, code, action, **data):
        try:
            self.call(action, **data)
        except HTTPError as error:
            payload = json.load(error)
            assert payload['error'] == code, payload
            return payload
        raise AssertionError(f'{action} 应拒绝 {code}')


def inline_manifest(path):
    """把清单里的 {"path": "..."} 引用展开为内联单元文档，供 HTTP 接口使用。"""
    manifest = json.loads(Path(path).read_text(encoding='utf-8'))
    units = []
    for ref in manifest['units']:
        if isinstance(ref, str):
            ref = {'path': ref}
        if ref.get('format') == 'yunstep-unit:v1':
            units.append(ref)
        else:
            units.append(json.loads((Path(path).parent / ref['path']).read_text(encoding='utf-8')))
    manifest['units'] = units
    return manifest


def _rule_brief(report):
    return [{'id': rule['id'], 'line': rule['location']['line'],
              'path': rule['location']['path'], 'head': rule['head_relation']}
            for rule in report['rules']]


def phase_contracts():
    """分别检查两个维护方提交的单元合约（互不依赖即可通过）。"""
    reports = {uid: unit_contract_report(check_unit_file(path))
               for uid, path in UNIT_FILES.items()}
    collector = reports['collector']
    reachability = reports['reachability']

    assert collector['maintainer']['name'] == '采集维护方'
    assert reachability['maintainer']['name'] == '可达性维护方'

    c_node = next(item for item in collector['relations'] if item['name'] == 'node')
    r_node = next(item for item in reachability['relations'] if item['name'] == 'node')
    assert c_node['visibility'] == 'private' and r_node['visibility'] == 'private'
    assert [col['name'] for col in c_node['columns']] == ['device']
    assert [col['name'] for col in r_node['columns']] == ['label']
    # 同名私有关系在两份单元里各有声明、字段形状不同，链接后不得碰撞。

    link_decl = next(item for item in collector['relations'] if item['name'] == 'link')
    assert link_decl['visibility'] == 'public'
    assert [col['name'] for col in link_decl['columns']] == ['src', 'dst']
    assert link_decl['contributors'] == ['reachability']
    sig_loc = link_decl['columns'][0]['location']
    assert sig_loc['line'] and sig_loc['file'].endswith('collector.json')

    imp = reachability['imports'][0]
    assert imp['name'] == 'link' and imp['from'] == 'collector'
    assert [col['name'] for col in imp['columns']] == ['src', 'dst']

    extend = next(rule for rule in reachability['rules'] if rule['id'] == 'extend_path')
    assert extend['location']['line'] and extend['head_term_locations']
    return {
        'collector': {'file': collector['file'], 'maintainer': collector['maintainer'],
                      'relations': [{'name': r['name'], 'visibility': r['visibility'],
                                     'columns': [c['name'] for c in r['columns']]}
                                    for r in collector['relations']],
                      'rules': _rule_brief(collector),
                      'facts': collector['facts']},
        'reachability': {'file': reachability['file'], 'maintainer': reachability['maintainer'],
                         'relations': [{'name': r['name'], 'visibility': r['visibility'],
                                        'columns': [c['name'] for c in r['columns']]}
                                       for r in reachability['relations']],
                         'imports': reachability['imports'],
                         'rules': _rule_brief(reachability),
                         'facts': reachability['facts']},
        'private_name_collision_demo': '两个单元都声明私有关系 node（device vs label）',
        'public_signature': {'relation': 'link', 'ordered_columns': ['src:text', 'dst:text'],
                             'declared_at': sig_loc},
        'grant': 'collector.link.contributors = ["reachability"]',
    }


def phase_order(desk):
    """字段次序不合的导入：文件加载给出行列，HTTP 给出指针路径，两处都单独定位。"""
    file_payload = None
    try:
        load_link(MANIFESTS['order'])
    except Problem as error:
        assert error.code == 'signature_order_mismatch'
        details = error.details
        assert details['index'] == 0
        assert [f['name'] for f in details['expected']] == ['src', 'dst']
        assert [f['name'] for f in details['actual']] == ['dst', 'src']
        assert 'reachability_bad_order.json' in error.location
        actual_loc = details['actual_field']['location']
        assert actual_loc['line'] == 15 and actual_loc['column'] == 18
        expected_loc = details['expected_field']['location']
        assert expected_loc['file'].endswith('collector.json') and expected_loc['line'] == 41
        file_payload = error.payload()
    assert file_payload is not None

    http_payload = desk.expect('signature_order_mismatch', 'link-check',
                               manifest=inline_manifest(MANIFESTS['order']))
    assert http_payload['details']['index'] == 0
    assert http_payload['details']['actual'][0]['name'] == 'dst'
    assert http_payload['location'] == 'units[1]#imports[0].columns[0].name'
    return {
        'code': file_payload['error'],
        'file_location': file_payload['location'],
        'http_location': http_payload['location'],
        'first_mismatch_index': 0,
        'expected_first_field': 'src:text @ collector.json:41',
        'actual_first_field': 'dst:text @ reachability_bad_order.json:15:18',
        'message': file_payload['message'],
    }


def phase_cycle(desk):
    """换一条规则（extend_path → extend_blocked）后，组合图出现跨单元负环。"""
    link = load_link(MANIFESTS['cycle'])
    assert len(link.program.rules) == 7  # 合并后规则总数不变
    try:
        compile_link(link)
        raise AssertionError('组合负环应当被编译拒绝')
    except Problem as error:
        assert error.code == 'negative_cycle'
        details = error.details
        negative_rule = details['negative_rule']
        assert negative_rule['unit'] == 'reachability'
        assert negative_rule['rule_id'] == 'extend_blocked'
        assert 'reachability_cycle.json' in error.location
        assert negative_rule['location']['line'] == 73
        edge_kinds = [(edge['origins'][0]['rule_id'], edge['negative'],
                       edge['from_label'], edge['to_label']) for edge in details['cycle']]
        assert ('extend_blocked', True, 'link', 'reachability/blocked') in edge_kinds
        assert ('blocked_index', False, 'reachability/blocked', 'link') in edge_kinds
        file_payload = error.payload()

    http_plan = desk.expect('negative_cycle', 'link-plan',
                            manifest=inline_manifest(MANIFESTS['cycle']))
    http_exec = desk.expect('negative_cycle', 'link-execute',
                            manifest=inline_manifest(MANIFESTS['cycle']))
    assert http_plan['details']['negative_rule']['rule_id'] == 'extend_blocked'
    assert http_exec['details']['negative_rule']['rule_id'] == 'extend_blocked'
    assert http_plan['location'] == 'units[1]#rules[2]'

    good_doc = json.loads(UNIT_FILES['reachability'].read_text(encoding='utf-8'))
    cycle_doc = json.loads((UNITS_DIR / 'reachability_cycle.json').read_text(encoding='utf-8'))
    good_ids = [rule['id'] for rule in good_doc['rules']]
    cycle_ids = [rule['id'] for rule in cycle_doc['rules']]
    assert set(good_ids) - set(cycle_ids) == {'extend_path'}
    assert set(cycle_ids) - set(good_ids) == {'extend_blocked'}
    swapped = next(rule for rule in cycle_doc['rules'] if rule['id'] == 'extend_blocked')
    assert any(atom.get('not') for atom in swapped['body'])
    return {
        'code': file_payload['error'],
        'file_location': file_payload['location'],
        'message': file_payload['message'],
        'cycle_edges': [{'edge': f"{e['from_label']} {'-not->' if e['negative'] else '+->'} {e['to_label']}",
                         'rule': e['origins'][0]['rule_id'] if e['origins'] else None,
                         'unit': e['origins'][0]['unit'] if e['origins'] else None,
                         'file': Path(e['origins'][0]['location']['file']).name
                         if e['origins'] and e['origins'][0]['location'] else None}
                        for e in file_payload['details']['cycle']],
        'http_location': http_plan['location'],
        'single_rule_swap': {'removed': 'extend_path（跨单元正递归）',
                             'added': 'extend_blocked（含 blocked 负体）'},
    }


def phase_good(desk):
    """先通过跨单元正递归；再核对计划/见证来源，并用平铺单文档核对真值。"""
    manifest = inline_manifest(MANIFESTS['good'])
    run = desk.call('link-execute', manifest=manifest)
    run_key = run['run']
    assert run['link']['id'] == 'telemetry-reach-good'
    assert run['result_hash'] and len(run['result_hash']) == 64

    link_page = desk.call('relation', run=run_key, relation='link', size=100)
    assert link_page['total'] == 10
    expected_rows = [[f'n{i}', f'n{j}'] for i in range(5) for j in range(i + 1, 5)]
    assert link_page['rows'] == expected_rows

    stale = desk.call('relation', run=run_key, relation='reachability__stale', size=10)
    assert stale['rows'] == [['n5']]
    collector_node = desk.call('relation', run=run_key, relation='collector__node', size=10)
    reach_node = desk.call('relation', run=run_key, relation='reachability__node', size=10)
    assert collector_node['total'] == 5 and reach_node['total'] == 6
    blocked = desk.call('relation', run=run_key, relation='reachability__blocked', size=10)
    assert blocked['total'] == 4

    probe = desk.call('probe', run=run_key, relation='link', row=['n0', 'n4'])
    assert probe['present'] and probe['round'] is not None
    assert probe['origin']['unit'] == 'reachability'
    assert probe['origin']['rule_id'] == 'extend_path'

    # HTTP 见证：跨边界仍须带回双方原始规则身份与字段签名结构。
    proof = desk.call('proof', run=run_key, relation='link', row=['n0', 'n4'], nodes=120)
    assert not proof['truncated']
    origin_units, origin_rules, http_field_shapes = set(), set(), []
    relation_trace_units = set()
    for node in proof['nodes']:
        if node.get('relation_origin'):
            relation_trace_units.add(node['relation_origin']['unit'])
        origin = node.get('origin')
        if origin:
            origin_units.add(origin['unit'])
            origin_rules.add(f"{origin['unit']}/{origin['rule_id']}")
            for field in origin['head_fields']:
                http_field_shapes.append(f"{field['index']}:{field['name']}:{field['type']}")
            assert origin['location']['path']
    assert origin_units == {'collector', 'reachability'}
    assert {'collector/collect_direct', 'collector/collect_reported',
            'reachability/extend_path'} <= origin_rules
    assert 'collector' in relation_trace_units
    assert '0:src:text' in http_field_shapes and '1:dst:text' in http_field_shapes

    # 可达性方私有关系的见证：stale(n5) 由 stale_mark 用低层 reachable 缺席判定，
    # 其正支持落在 reachability 私有的 node 事实，缺席证据指向私有的 reachable。
    stale_proof = desk.call('proof', run=run_key,
                            relation='reachability__stale', row=['n5'], nodes=60)
    stale_root = stale_proof['nodes'][0]
    assert stale_root['origin']['unit'] == 'reachability'
    assert stale_root['origin']['rule_id'] == 'stale_mark'
    assert stale_root['relation_origin']['local_name'] == 'stale'
    stale_support_units = {link['relation_origin']['unit'] for node in stale_proof['nodes']
                           for link in node.get('supports', []) if link.get('relation_origin')}
    stale_absent = [item for node in stale_proof['nodes'] for item in node.get('absent', [])]
    assert any(item['relation'] == 'reachability__reachable'
               and item['relation_origin']['unit'] == 'reachability' for item in stale_absent)
    assert 'reachability' in stale_support_units
    relation_trace_units.update({stale_root['relation_origin']['unit'], *stale_support_units,
                                 *(item['relation_origin']['unit'] for item in stale_absent
                                   if item.get('relation_origin'))})
    assert {'collector', 'reachability'} <= relation_trace_units

    # 文件级来源：磁盘清单在进程内复算并追查见证，字段位置必须落到文件行列。
    linked = load_link(MANIFESTS['good'])
    file_model = execute_link(linked)
    assert result_identity(file_model) == run['result_hash']
    file_proof = explain(file_model, "link", ["n0", "n4"], limit=120)
    field_refs = []
    file_origin_rules = set()
    for node in file_proof['nodes']:
        origin = node.get('origin')
        if origin:
            file_origin_rules.add(f"{origin['unit']}/{origin['rule_id']}")
            for field in origin['head_fields']:
                location = field.get('location') or {}
                if location.get('line'):
                    field_refs.append(f"{field['name']}:{field['type']}@"
                                      f"{Path(location['file']).name}:{location['line']}")
    assert {'collector/collect_direct', 'collector/collect_reported',
            'reachability/extend_path'} <= file_origin_rules
    assert 'src:text@collector.json:41' in field_refs
    assert 'dst:text@collector.json:42' in field_refs
    file_stale_proof = explain(file_model, "reachability__stale", ["n5"], limit=60)
    file_stale_root = file_stale_proof['nodes'][0]
    stale_field_refs = [f"{f['name']}@{Path(f['location']['file']).name}:{f['location']['line']}"
                        for f in file_stale_root['origin']['head_fields']]
    assert 'node@reachability.json:46' in stale_field_refs
    stale_absent_detail = [item for node in file_stale_proof['nodes']
                           for item in node.get('absent', [])]
    assert any(item['relation'] == 'reachability__reachable' for item in stale_absent_detail)

    plan_rules = []
    for stage in run['link_plan']['strata']:
        for entry in stage['rules']:
            origin = entry['origin']
            location = origin['location'] or {}
            plan_rules.append({'global_id': entry['id'], 'unit': origin['unit'],
                               'rule_id': origin['rule_id'],
                               'location': f"{Path(location['file']).name}:{location['line']}"
                               if location.get('line') else location.get('path')})
    assert any(item['unit'] == 'collector' and item['rule_id'] == 'collect_direct'
               for item in plan_rules)
    assert any(item['unit'] == 'reachability' and item['rule_id'] == 'extend_path'
               for item in plan_rules)
    assert len(run['link']['rule_origins']) == 7
    public = {item['name']: item for item in run['link']['public_relations']}
    assert public['link']['owner_unit'] == 'collector'
    assert public['link']['contributors'] == ['reachability']

    # 浏览器 /link 页面的场景按钮走 link-scenario：服务端直接加载仓库样例，
    # 因此经 HTTP 取得的计划与见证也带文件行列定位。
    scenario = desk.call('link-scenario', scenario='good')
    assert scenario['link']['public_relations'][0]['signature'][0]['location']['line'] == 41
    sc_proof = desk.call('proof', run=scenario['run'], relation='link',
                         row=['n0', 'n4'], nodes=120)
    sc_root = sc_proof['nodes'][0]
    assert sc_root['origin']['location']['line'] == 73
    assert sc_root['origin']['head_fields'][0]['location']['file'].endswith('collector.json')
    cyc_scenario = desk.expect('negative_cycle', 'link-scenario', scenario='cycle')
    assert 'reachability_cycle.json:73:5' in cyc_scenario['location']
    order_scenario = desk.expect('signature_order_mismatch', 'link-scenario', scenario='order')
    assert 'reachability_bad_order.json:15:18' in order_scenario['location']

    # 等价的平铺单文档走原 /execute 入口，指纹与逐行真值必须一致。
    flat_document = flatten_document(linked)
    assert set(flat_document) == {'relations', 'rules', 'facts'}
    flat_run = desk.call('execute', document=flat_document)
    assert flat_run['result_hash'] == run['result_hash']
    assert flat_run['input_hash'] == run['input_hash']
    flat_page = desk.call('relation', run=flat_run['run'], relation='link', size=100)
    assert flat_page['rows'] == link_page['rows']
    flat_stale = desk.call('relation', run=flat_run['run'],
                           relation='reachability__stale', size=10)
    assert flat_stale['rows'] == stale['rows']

    return {
        'linked_result_hash': run['result_hash'],
        'flattened_result_hash': flat_run['result_hash'],
        'input_hash_match': run['input_hash'] == flat_run['input_hash'],
        'link_rows': link_page['rows'],
        'stale_rows': stale['rows'],
        'rounds': len(run['rounds']),
        'work': run['work'],
        'proof_nodes': len(proof['nodes']),
        'proof_origin_units': sorted(origin_units),
        'proof_origin_rules': sorted(origin_rules),
        'field_locations_in_witness': sorted(set(field_refs)),
        'stale_witness': {'root_rule': stale_root['origin']['rule_id'],
                          'absent_relations': sorted({item['relation'] for item in stale_absent}),
                          'head_fields': stale_field_refs},
        'plan_rule_origins': plan_rules,
        'flatten_entry': 'POST /api/yunstep/execute（原单文档入口）',
    }


WORKFLOWS = {'contracts': phase_contracts, 'good': phase_good,
             'cycle': phase_cycle, 'order': phase_order}


def main():
    parser = argparse.ArgumentParser(description='蕴阶多单元链接工作台示例')
    parser.add_argument('workflow', choices=[*WORKFLOWS, 'all'], nargs='?', default='all')
    args = parser.parse_args()
    with server('127.0.0.1', 0) as http:
        thread = Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            desk = LinkDesk(http.server_port)
            selected = WORKFLOWS if args.workflow == 'all' else {args.workflow: WORKFLOWS[args.workflow]}
            for name, demo in selected.items():
                result = demo(desk) if name in ('order', 'cycle', 'good') else demo()
                print(name, json.dumps(result, ensure_ascii=False), flush=True)
        finally:
            http.shutdown()
            thread.join()


if __name__ == '__main__':
    main()
