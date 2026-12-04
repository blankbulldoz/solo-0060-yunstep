"""通过实际 HTTP 服务演示每条工作流及其拒绝路径。"""
import argparse
import json
from copy import deepcopy
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from examples.labs import propagation, redundancy, sparse_redundancy
from yunstep.httpd import server


class Desk:
    def __init__(self, port, document=None):
        self.url = f'http://127.0.0.1:{port}'
        self.document = document if document is not None else propagation()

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
    assert 'awake_station' in error['location'] and 'silent_station' in error['location']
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


def measure_count(desk):
    run = desk.execute()['run']
    ridge = desk.call('relation', run=run, relation='source_count')
    rows = {tuple(row[:2]): row[2] for row in ridge['rows']}
    # 同一源经两条路径到达只计一次；不同能力分别计数；无贡献的组保留零值
    assert rows[('sync', 'ridge')] == 2 and rows[('timing', 'ridge')] == 1
    assert rows[('timing', 'gorge')] == 0 and rows[('sync', 'cold')] == 0
    assert ridge['total'] == len(desk.document['facts']['receiver']) * len(desk.document['facts']['ability'])
    redundant = desk.call('relation', run=run, relation='redundant')
    assert sorted(redundant['rows']) == [['hub', 'sync'], ['ridge', 'sync']]
    proof = desk.call('proof', run=run, relation='source_count', row=['sync', 'ridge', 2])
    node = proof['nodes'][0]
    assert node['kind'] == 'measure' and node['count'] == 2 and node['distinct_sources'] == ['alpha', 'bravo']
    zero = desk.call('proof', run=run, relation='source_count', row=['timing', 'gorge', 0])
    assert zero['nodes'][0]['count'] == 0 and zero['nodes'][0]['distinct_sources'] == []
    small = desk.call('proof', run=run, relation='source_count', row=['sync', 'ridge', 2], nodes=1)
    assert small['truncated'] and small['nodes'][0]['count'] == 2
    return {'ridge_sync': rows[('sync', 'ridge')], 'zero_groups': sum(1 for value in rows.values() if value == 0),
            'redundant': redundant['rows'], 'accurate_under_cap': small['nodes'][0]['count']}


def measure_cycle(desk):
    direct = deepcopy(desk.document)
    direct['rules'][1]['body'].append({'relation': 'source_count', 'terms': ['?cap', '?s', '?n']})
    direct_error = desk.expect('count_cycle', 'plan', document=direct)
    assert 'distinct_sources' in direct_error['location'] and 'seed_contribution' in direct_error['location']
    indirect = deepcopy(desk.document)
    indirect['rules'].append({
        'id': 'loop_back',
        'head': {'relation': 'contribution', 'terms': ['?src', '?cap', '?s']},
        'body': [{'relation': 'redundant', 'terms': ['?s', '?cap']},
                 {'relation': 'origin', 'terms': ['?src', '?cap']}]})
    indirect_error = desk.expect('count_cycle', 'plan', document=indirect)
    assert all(name in indirect_error['location'] for name in
               ('distinct_sources', 'loop_back', 'mark_redundant'))
    return {'direct': direct_error['location'], 'indirect': indirect_error['location']}


def measure_flip(desk):
    before = desk.execute()
    changes = [{'op': 'remove', 'relation': 'origin', 'row': ['bravo', 'sync']}]
    after = desk.call('patch', run=before['run'], changes=changes)
    before_redundant = desk.call('relation', run=before['run'], relation='redundant')
    after_redundant = desk.call('relation', run=after['run'], relation='redundant')
    after_count = desk.call('relation', run=after['run'], relation='source_count')
    rows = {tuple(row[:2]): row[2] for row in after_count['rows']}
    assert ['ridge', 'sync'] in before_redundant['rows']
    assert ['ridge', 'sync'] not in after_redundant['rows']
    assert rows[('sync', 'ridge')] == 1 and rows[('sync', 'hub')] == 1
    diff = desk.call('compare', left=before['run'], right=after['run'], relation='redundant')
    assert diff['removed_count'] == 2 and diff['added_count'] == 0
    return {'flipped_off': diff['removed'], 'ridge_sync_count': rows[('sync', 'ridge')]}


def measure_sparse(desk):
    sparse = sparse_redundancy()
    run = desk.call('execute', document=sparse, limit=2000000)
    measure_journal = next(item for item in run['rounds'] if item['kind'] == 'measure')
    expected_groups = len(sparse['facts']['receiver']) * len(sparse['facts']['ability'])
    assert measure_journal['groups'] == expected_groups
    assert measure_journal['scanned'] == 3
    first = desk.call('relation', run=run['run'], relation='source_count', size=100)
    assert first['total'] == expected_groups
    nonzero = sum(1 for offset in range(0, first['total'], 100)
                  for row in desk.call('relation', run=run['run'], relation='source_count',
                                       offset=offset, size=100)['rows'] if row[2] > 0)
    assert nonzero == 2
    return {'groups': measure_journal['groups'], 'scanned': measure_journal['scanned'],
            'nonzero': nonzero, 'measure_work': measure_journal['work']}


WORKFLOWS = {'compile': compile_input, 'plan': plan_strata, 'execute': execute, 'relation': relation,
             'proof': proof, 'probe': probe, 'patch': patch, 'compare': compare,
             'receipt': receipt, 'replay': replay,
             'measure_count': measure_count, 'measure_cycle': measure_cycle,
             'measure_flip': measure_flip, 'measure_sparse': measure_sparse}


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
                document = redundancy() if name in ('measure_count', 'measure_cycle', 'measure_flip') else None
                print(name, json.dumps(demo(Desk(http.server_port, document)), ensure_ascii=False))
        finally:
            http.shutdown()
            thread.join()


if __name__ == '__main__':
    main()
