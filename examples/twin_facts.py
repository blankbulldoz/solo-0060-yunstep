"""用同一编译产物跑两套事实版本，证明计划与运行事实的边界。

inproc：直接经过 Workbench 核对编译产物的对象身份、失败修订、
        同名列数但字段次序或类型不合的来源在运行前拒绝，以及各自凭证复算。
http  ：在实际 HTTP 服务上用公开入口 fact_run/patch/receipt/replay 复演同一时序，
        包括两次执行之间插入一次失败修订，并交错读取两个运行。
"""
import argparse
import copy
import json
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from examples.labs import propagation
from yunstep.errors import Problem
from yunstep.httpd import server
from yunstep.workbench import Workbench

# 重构前基线运行的指纹（见 examples/desk_walk execute/replay），重构后必须仍可复核。
BASELINE_INPUT_HASH = 'cba04cb0e6992589114ce5144f74f1de500964a0143bceed682e45e637858767'
BASELINE_RESULT_HASH = '158201664e40ea8ce9891046e2c8254d313c0e0858016386415b54ca1c1ea3f7'


def fact_versions(document):
    """v1 保留原始事实；v2 仅把低层 offline 事实从 gorge 换到 ridge。"""
    inputs = [item for item in document['relations'] if item['role'] == 'input']
    v1 = {'relations': copy.deepcopy(inputs), 'facts': copy.deepcopy(document['facts'])}
    v2 = {'relations': copy.deepcopy(inputs), 'facts': copy.deepcopy(document['facts'])}
    v2['facts']['offline'] = [['ridge']]
    return v1, v2


def inproc():
    desk = Workbench()
    document = propagation()
    source_v1, source_v2 = fact_versions(document)
    evidence = {}

    # 一次编译：计划不再携带事实，两套事实沿同一对象往下取数据。
    plan = desk.compile(document)
    assert not hasattr(plan.program, 'facts'), '编译产物不得再内嵌事实'
    run_v1 = desk.run_plan(plan, source_v1)
    run_v2 = desk.run_plan(plan, source_v2)
    model_v1 = desk.runs.get(run_v1['run']).model
    model_v2 = desk.runs.get(run_v2['run']).model
    evidence['shared_compiled_artifact'] = {
        'plan_is_fact_free': not hasattr(plan.program, 'facts'),
        'v1_uses_compiled_plan': model_v1.plan is plan,
        'v2_uses_compiled_plan': model_v2.plan is plan,
        'facts_are_separate_objects': model_v1.facts is not model_v2.facts,
    }
    assert model_v1.plan is model_v2.plan is plan

    # 低层否定（not offline）在两套事实下得出相反结论。
    assert ('ridge',) in model_v1.rows['awake'] and ('ridge',) not in model_v1.rows['silent']
    assert ('ridge', 'sync') in model_v1.rows['emits']
    assert ('ridge',) not in model_v2.rows['awake'] and ('ridge',) in model_v2.rows['silent']
    assert ('ridge', 'sync') not in model_v2.rows['emits']
    evidence['opposite_low_level_negation'] = {
        'v1': {'offline': [['gorge']], 'awake(ridge)': True, 'silent(ridge)': False,
               'emits(ridge,sync)': True, 'emits_rows': len(model_v1.rows['emits'])},
        'v2': {'offline': [['ridge']], 'awake(ridge)': False, 'silent(ridge)': True,
               'emits(ridge,sync)': False, 'emits_rows': len(model_v2.rows['emits'])},
    }

    # 交错读取：先读 v2，再读 v1，再回 v2，两个封闭运行互不串扰。
    probe_v2 = ('ridge',) in model_v2.rows['silent']
    probe_v1 = ('ridge',) not in model_v1.rows['silent']
    witness_v1 = model_v1.witnesses['emits'][('ridge', 'sync')].rule
    probe_v2_again = ('ridge', 'sync') not in model_v2.rows['emits']
    evidence['interleaved_reads'] = {'v2_silent_ridge': probe_v2, 'v1_silent_ridge': not probe_v1,
                                     'v1_witness_rule': witness_v1, 'v2_still_missing': probe_v2_again}
    assert probe_v2 and probe_v1 and probe_v2_again

    # 两次执行之间插入一次失败修订：新增已存在的行，整批拒绝，不发布新运行。
    runs_before = len(desk.runs._runs)
    try:
        desk.patch(run_v1['run'], [{'op': 'add', 'relation': 'offline', 'row': ['gorge']}])
        raise AssertionError('冲突修订应被拒绝')
    except Problem as problem:
        failed_revision = {'error': problem.code, 'status': problem.status, 'location': problem.location}
    assert len(desk.runs._runs) == runs_before
    assert desk.runs.get(run_v1['run']).result_hash == run_v1['result_hash']
    evidence['failed_revision'] = failed_revision

    # 运行前拒绝同名同列数但字段次序或字段类型不合的事实来源。
    rejections = []
    for label, mutate in (
        ('column_renamed', lambda rel: rel['columns'].__setitem__(0, {'name': 'node', 'type': 'text'})),
        ('column_type_swapped', lambda rel: rel['columns'].__setitem__(0, {'name': 'station', 'type': 'int'})),
    ):
        bad = copy.deepcopy(source_v2)
        offline = next(item for item in bad['relations'] if item['name'] == 'offline')
        mutate(offline)
        try:
            desk.run_plan(plan, bad)
            raise AssertionError(label + ' 来源应在运行前拒绝')
        except Problem as problem:
            rejections.append({'case': label, 'error': problem.code, 'location': problem.location})
    bad_row = copy.deepcopy(source_v2)
    bad_row['facts']['offline'] = [[7]]
    try:
        desk.run_plan(plan, bad_row)
        raise AssertionError('类型不合的元组应拒绝')
    except Problem as problem:
        rejections.append({'case': 'row_type_mismatch', 'error': problem.code,
                           'location': problem.location})
    evidence['fact_source_rejections'] = rejections

    # 每次导出与复算都使用该次自己的事实；原 v1 凭证和基线指纹仍可复核。
    from yunstep.receipts import issue, replay
    receipts = {name: issue(model, run['input_hash'], run['result_hash'])
                for name, model, run in (('v1', model_v1, run_v1), ('v2', model_v2, run_v2))}
    assert receipts['v1']['format'] == 'yunstep-receipt:v1'
    assert receipts['v1']['document']['facts']['offline'] == [('gorge',)]
    assert receipts['v2']['document']['facts']['offline'] == [('ridge',)]
    replayed = {name: replay(token) for name, token in receipts.items()}
    assert replayed['v1'][2] == run_v1['result_hash'] and replayed['v2'][2] == run_v2['result_hash']
    assert replayed['v1'][1] != replayed['v2'][1]
    assert replayed['v1'][0].facts.rows['offline'] == frozenset({('gorge',)})
    assert replayed['v2'][0].facts.rows['offline'] == frozenset({('ridge',)})
    evidence['receipts'] = {
        'format': receipts['v1']['format'],
        'v1_input_hash': run_v1['input_hash'], 'v2_input_hash': run_v2['input_hash'],
        'distinct_input_hashes': run_v1['input_hash'] != run_v2['input_hash'],
        'v1_replayed_result_hash': replayed['v1'][2],
        'v2_replayed_result_hash': replayed['v2'][2],
        'v1_matches_baseline_input': run_v1['input_hash'] == BASELINE_INPUT_HASH,
        'v1_matches_baseline_result': run_v1['result_hash'] == BASELINE_RESULT_HASH,
    }
    assert run_v1['input_hash'] == BASELINE_INPUT_HASH
    assert run_v1['result_hash'] == BASELINE_RESULT_HASH
    return evidence


class HttpClient:
    def __init__(self, port):
        self.url = f'http://127.0.0.1:{port}'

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
            payload['http_status'] = error.code
            return payload
        raise AssertionError(f'{action} 应拒绝 {code}')


def http():
    document = propagation()
    source_v1, source_v2 = fact_versions(document)
    evidence = {}
    with server('127.0.0.1', 0) as httpd:
        thread = Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            client = HttpClient(httpd.server_port)
            run_v1 = client.call('execute', document=document)
            # 同一服务内复用已发布运行的编译产物装载第二套事实，无需再交完整文档。
            run_v2 = client.call('fact_run', run=run_v1['run'], source=source_v2)
            evidence['two_runs_one_compiled_plan'] = {
                'v1_run': run_v1['run'], 'v2_run': run_v2['run'],
                'same_plan_description': run_v1['plan'] == run_v2['plan'],
                'v1_result_hash': run_v1['result_hash'], 'v2_result_hash': run_v2['result_hash'],
            }
            assert run_v1['plan'] == run_v2['plan'] and run_v1['result_hash'] != run_v2['result_hash']

            # 交错读取两个运行的探针与见证。
            ridge_v1 = client.call('probe', run=run_v1['run'], relation='silent', row=['ridge'])
            ridge_v2 = client.call('probe', run=run_v2['run'], relation='silent', row=['ridge'])
            witness = client.call('proof', run=run_v1['run'], relation='emits',
                                  row=['ridge', 'sync'], nodes=5)
            ridge_v1_again = client.call('probe', run=run_v1['run'], relation='emits',
                                         row=['ridge', 'sync'])
            evidence['interleaved_reads'] = {
                'v1_silent(ridge)': ridge_v1['present'], 'v2_silent(ridge)': ridge_v2['present'],
                'v1_witness_rule': witness['nodes'][0]['rule'],
                'v1_emits(ridge,sync)_after_interleaving': ridge_v1_again['present'],
            }
            assert not ridge_v1['present'] and ridge_v2['present'] and ridge_v1_again['present']

            # 两次执行之间的失败修订：冲突变更被拒，旧运行仍可独立查看。
            conflict = client.expect('fact_conflict', 'patch', run=run_v1['run'],
                                     changes=[{'op': 'add', 'relation': 'offline', 'row': ['gorge']}])
            still_there = client.call('probe', run=run_v1['run'], relation='emits',
                                      row=['ridge', 'sync'])
            evidence['failed_revision'] = {'error': conflict['error'],
                                           'http_status': conflict['http_status'],
                                           'old_run_still_present': still_there['present']}
            assert still_there['present']

            # 字段次序/类型不合的来源在运行前拒绝。
            rejections = []
            for label, column in (
                ('column_renamed', {'name': 'node', 'type': 'text'}),
                ('column_type_swapped', {'name': 'station', 'type': 'int'}),
            ):
                bad = copy.deepcopy(source_v2)
                next(item for item in bad['relations'] if item['name'] == 'offline')['columns'][0] = column
                payload = client.expect('invalid_input', 'fact_run', run=run_v1['run'], source=bad)
                rejections.append({'case': label, 'location': payload['location']})
            evidence['fact_source_rejections'] = rejections

            # 各自凭证在全新实例上独立复算，复算使用凭证自带的那次事实。
            token_v1 = client.call('receipt', run=run_v1['run'])
            token_v2 = client.call('receipt', run=run_v2['run'])
            assert token_v1['document']['facts']['offline'] == [['gorge']]
            assert token_v2['document']['facts']['offline'] == [['ridge']]
            evidence['own_facts_in_receipts'] = {
                'v1_offline': token_v1['document']['facts']['offline'],
                'v2_offline': token_v2['document']['facts']['offline'],
            }
        finally:
            httpd.shutdown()
            thread.join()

    with server('127.0.0.1', 0) as fresh:
        thread = Thread(target=fresh.serve_forever, daemon=True)
        thread.start()
        try:
            receiver = HttpClient(fresh.server_port)
            receiver.expect('unknown_run', 'receipt', run=run_v1['run'])
            replay_v1 = receiver.call('replay', receipt=token_v1)
            replay_v2 = receiver.call('replay', receipt=token_v2)
            evidence['independent_replay'] = {
                'v1_result_hash': replay_v1['result_hash'], 'v2_result_hash': replay_v2['result_hash'],
                'v1_matches_origin': replay_v1['result_hash'] == run_v1['result_hash'],
                'v2_matches_origin': replay_v2['result_hash'] == run_v2['result_hash'],
                'new_run_handles': replay_v1['run'] != run_v1['run'],
                'v1_baseline_fingerprint_kept': replay_v1['result_hash'] == BASELINE_RESULT_HASH,
            }
            assert replay_v1['result_hash'] == run_v1['result_hash']
            assert replay_v2['result_hash'] == run_v2['result_hash']
        finally:
            fresh.shutdown()
            thread.join()
    return evidence


WORKFLOWS = {'inproc': inproc, 'http': http}


def main():
    parser = argparse.ArgumentParser(description='同一编译产物双事实版本演示')
    parser.add_argument('workflow', choices=(*WORKFLOWS, 'all'))
    args = parser.parse_args()
    selected = WORKFLOWS if args.workflow == 'all' else {args.workflow: WORKFLOWS[args.workflow]}
    for name, demo in selected.items():
        print(name, json.dumps(demo(), ensure_ascii=False))


if __name__ == '__main__':
    main()
