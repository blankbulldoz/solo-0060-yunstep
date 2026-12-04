"""通过实际 HTTP 服务演示每条工作流及其拒绝路径。"""
import argparse
import json
from copy import deepcopy
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from examples.labs import blocked, propagation
from yunstep.httpd import server


class Desk:
    def __init__(self, port):
        self.url = f'http://127.0.0.1:{port}'
        self.document = propagation()

    def call(self, action, **data):
        request = Request(f'{self.url}/api/yunstep/{action}', json.dumps(data).encode(),
                          {'Content-Type': 'application/json'})
        with urlopen(request, timeout=5) as response:
            return json.load(response)

    def expect(self, code, action, **data):
        try:
            self.call(action, **data)
        except HTTPError as error:
            payload = json.load(error)
            assert payload['error'] == code, payload
            return payload
        raise AssertionError(f'{action} 应拒绝 {code}')

    def execute(self):
        return self.call('execute', document=self.document)


def compile_input(desk):
    with urlopen(desk.url, timeout=5) as response:
        assert '推导检查台' in response.read().decode()
    plan = desk.call('plan', document=desk.document)
    invalid = deepcopy(desk.document)
    invalid['rules'][0]['head']['terms'] = ['?free']
    error = desk.expect('invalid_input', 'plan', document=invalid)
    assert len(plan['relations']) == 8 and 'free' in error['message']
    return {'relations': len(plan['relations']), 'rejected_at': error['location']}


def plan_strata(desk):
    plan = desk.call('plan', document=desk.document)
    indexed = {entry['name']: entry['stratum'] for entry in plan['relations']}
    assert indexed['silent'] > indexed['audible'] == indexed['emits'] > indexed['offline']
    invalid = deepcopy(desk.document)
    negative = invalid['rules'][0]['body'][1]
    negative['relation'] = 'silent'
    error = desk.expect('negative_cycle', 'plan', document=invalid)
    return {'strata': indexed, 'refused_edge': error['location']}


def execute(desk):
    run = desk.execute()
    assert sum(row['work'] for row in run['rounds']) == run['work']
    strata = {row['stratum']: row['added'] for row in run['rounds']}
    assert all(not added for added in strata.values()) and len(run['rounds']) > 4
    desk.expect('work_limit', 'execute', document=desk.document, limit=1)
    return {'work': run['work'], 'rounds': len(run['rounds']), 'result_hash': run['result_hash']}


def relation(desk):
    run = desk.execute()['run']
    first = desk.call('relation', run=run, relation='emits', size=3)
    second = desk.call('relation', run=run, relation='emits', size=3, offset=first['next'])
    assert first['total'] == 8 and first['rows'][-1] < second['rows'][0]
    desk.expect('invalid_input', 'relation', run=run, relation='emits', size=0)
    return {'page_1': first['rows'], 'page_2': second['rows'], 'total': first['total']}


def proof(desk):
    run = desk.execute()['run']
    target = {'run': run, 'relation': 'emits', 'row': ['ridge', 'sync']}
    view = desk.call('proof', **target)
    small = desk.call('proof', **target, nodes=1)
    assert view['nodes'][0]['rule'] == 'pass_signal' and not view['truncated'] and small['truncated']
    assert any(node['kind'] == 'fact' for node in view['nodes'])
    assert any(item['relation'] == 'offline' for node in view['nodes'] for item in node.get('absent', []))
    desk.expect('not_derived', 'proof', run=run, relation='emits', row=['cold', 'sync'])
    return {'root': view['nodes'][0], 'omitted_under_one_node': small['omitted']}


def probe(desk):
    run = desk.execute()['run']
    live = desk.call('probe', run=run, relation='emits', row=['ridge', 'sync'])
    dark = desk.call('probe', run=run, relation='emits', row=['cold', 'sync'])
    assert live['present'] and not dark['present'] and dark['round'] is None
    desk.expect('invalid_input', 'probe', run=run, relation='emits', row=['cold', True])
    return {'found': live, 'missing': dark}


def absence(desk):
    run = desk.execute()['run']
    loop = desk.call('absence', run=run, relation='emits', row=['cold', 'sync'])
    assert loop['complete'] and loop['checks']['spent'] <= loop['checks']['limit']
    passing, seed = loop['nodes'][0]['rules']
    assert seed['branches'][0]['needs'] == {'relation': 'source', 'row': ['cold', 'sync'],
                                            'stratum': 0, 'role': 'input'}
    first = passing['branches'][0]
    assert first['kind'] == 'missing' and first['needs']['row'] == ['dusk', 'sync']
    child = loop['nodes'][first['node']]
    assert any(branch['cycle'] and branch['node'] == 0
               for rule in child['rules'] for branch in rule['branches'])
    blocked_branch = desk.call('absence', run=run, relation='awake', row=['gorge'])
    branch = blocked_branch['nodes'][0]['rules'][0]['branches'][0]
    assert branch['kind'] == 'negative_block' and branch['present'][0]['relation'] == 'offline'
    partial = desk.call('absence', run=run, relation='emits', row=['cold', 'sync'], checks=2)
    assert not partial['complete'] and partial['checks']['spent'] == 2
    assert all(not rule['complete'] for rule in partial['nodes'][0]['rules'])
    desk.expect('not_absent', 'absence', run=run, relation='emits', row=['ridge', 'sync'])
    desk.expect('invalid_input', 'absence', run=run, relation='emits', row=['cold', True])
    sample = desk.call('execute', document=blocked())
    reach = desk.call('absence', run=sample['run'], relation='reach', row=['gorge'])
    hop = next(rule for rule in reach['nodes'][0]['rules'] if rule['rule'] == 'reach_hop')
    kinds = {branch['kind'] for branch in hop['branches']}
    assert {'negative_block', 'missing'} <= kinds and reach['complete']
    assert any(branch.get('cycle') for node in reach['nodes'] for rule in node['rules']
               for branch in rule['branches'])
    return {'cycle_nodes': len(loop['nodes']), 'blocked_by': branch['present'][0]['row'],
            'partial_after_checks': partial['checks']['spent'],
            'branch_kinds': sorted(kinds)}


def patched(desk):
    before = desk.execute()
    changes = [{'op': 'add', 'relation': 'offline', 'row': ['relay']}]
    after = desk.call('patch', run=before['run'], changes=changes)
    return before, after, changes


def patch(desk):
    before, after, changes = patched(desk)
    data = {'relation': 'emits', 'row': ['relay', 'sync']}
    assert desk.call('probe', run=before['run'], **data)['present']
    assert not desk.call('probe', run=after['run'], **data)['present']
    desk.expect('fact_conflict', 'patch', run=after['run'], changes=changes)
    desk.expect('work_limit', 'patch', run=before['run'], changes=changes, limit=1)
    assert desk.call('probe', run=before['run'], **data)['present']
    return {'original': before['result_hash'], 'patched': after['result_hash']}


def compare(desk):
    before, after, _ = patched(desk)
    data = {'left': before['run'], 'right': after['run'], 'relation': 'emits'}
    diff = desk.call('compare', **data, maximum=1)
    assert diff['removed_count'] == 2 and diff['shared_count'] == 6 and diff['truncated']
    renamed = deepcopy(desk.document)
    next(item for item in renamed['relations'] if item['name'] == 'emits')['columns'][0]['name'] = 'destination'
    other = desk.call('execute', document=renamed)
    desk.expect('schema_mismatch', 'compare', **{**data, 'right': other['run']})
    return diff


def receipt(desk):
    run = desk.execute()
    token = desk.call('receipt', run=run['run'])
    assert token['input_hash'] == run['input_hash'] and 'run' not in token
    desk.expect('unknown_run', 'receipt', run='f'*32)
    return {'format': token['format'], 'input_hash': token['input_hash']}


def replay(desk):
    run = desk.execute()
    token = desk.call('receipt', run=run['run'])
    with server('127.0.0.1', 0) as fresh:
        thread = Thread(target=fresh.serve_forever, daemon=True)
        thread.start()
        try:
            receiver = Desk(fresh.server_port)
            receiver.expect('unknown_run', 'receipt', run=run['run'])
            check = receiver.call('replay', receipt=token)
            assert check['run'] != run['run'] and check['result_hash'] == run['result_hash']
            edited = deepcopy(token)
            edited['document']['facts']['offline'].append(['hub'])
            receiver.expect('input_mismatch', 'replay', receipt=edited)
            receiver.expect('result_mismatch', 'replay', receipt={**token, 'result_hash': '0'*64})
        finally:
            fresh.shutdown()
            thread.join()
    return {'independent_result_hash': check['result_hash']}


WORKFLOWS = {'compile': compile_input, 'plan': plan_strata, 'execute': execute, 'relation': relation,
             'proof': proof, 'probe': probe, 'absence': absence, 'patch': patch, 'compare': compare,
             'receipt': receipt, 'replay': replay}


def main():
    parser = argparse.ArgumentParser(description='演示蕴阶生产工作流')
    parser.add_argument('workflow', choices=[*WORKFLOWS, 'all'])
    args = parser.parse_args()
    with server('127.0.0.1', 0) as http:
        thread = Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            selected = WORKFLOWS if args.workflow == 'all' else {args.workflow: WORKFLOWS[args.workflow]}
            for name, demo in selected.items():
                print(name, json.dumps(demo(Desk(http.server_port)), ensure_ascii=False))
        finally:
            http.shutdown()
            thread.join()


if __name__ == '__main__':
    main()
