"""分支修订交接（yunstep-branch-pack:v2）端到端自检与演示。

覆盖：
- 由一份基础运行构造两条相邻分支的交接包并下载为 JSON 文件；
- 在全新 HTTP 实例上整批独立复算，按父子关系查看每一步；
- 内容相同的步骤在两条分支上分别定位（不同步骤标识与运行句柄）；
- 独立发现挂错父运行、批内操作冲突、总额度耗尽、指纹篡改；
- 失败时给出失败步骤且整批不发布（HTTP 错误体与进程内索引双重核对）；
- 旧 v1 凭证的下载与单次复算保持可用。

用法：
    python3 -m examples.branches all
    python3 -m examples.branches build
    python3 -m examples.branches replay
    python3 -m examples.branches failures
    python3 -m examples.branches mirror
    python3 -m examples.branches legacy
"""
import argparse
import json
import tempfile
from copy import deepcopy
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from yunstep.branches import BRANCH_FORMAT, demo_spec
from yunstep.errors import Problem
from yunstep.httpd import server
from yunstep.workbench import Workbench


class Client:
    def __init__(self, port):
        self.url = f'http://127.0.0.1:{port}'

    def call(self, action, **data):
        request = Request(f'{self.url}/api/yunstep/{action}', json.dumps(data).encode(),
                          {'Content-Type': 'application/json'})
        with urlopen(request, timeout=10) as response:
            return json.load(response)

    def get(self, path):
        with urlopen(f'{self.url}{path}', timeout=10) as response:
            return response.read().decode()

    def expect(self, code, action, **data):
        try:
            self.call(action, **data)
        except HTTPError as error:
            payload = json.load(error)
            assert payload['error'] == code, payload
            return payload
        raise AssertionError(f'{action} 应拒绝 {code}')


def start_server():
    http = server('127.0.0.1', 0)
    thread = Thread(target=http.serve_forever, daemon=True)
    thread.start()
    return http, thread, Client(http.server_port)


def stop_server(http, thread):
    http.shutdown()
    thread.join()


def section_build():
    spec = demo_spec()
    http, thread, producer = start_server()
    pack_path = None
    try:
        pack = producer.call('handover', document=spec['document'],
                             branches=spec['branches'], quota=spec['quota'])
        assert pack['format'] == BRANCH_FORMAT
        assert pack['base']['format'] == 'yunstep-receipt:v1'
        assert [step['id'] for step in pack['steps']] == ['a1', 'a2', 'b1', 'b2']
        assert {step['branch'] for step in pack['steps']} == {'alpha', 'beta'}
        # demo 快捷构造与显式规格产出同一凭证指纹集合
        demo_pack = producer.call('handover', demo=True)
        assert demo_pack['base']['result_hash'] == pack['base']['result_hash']
        assert [s['result_hash'] for s in demo_pack['steps']] == \
               [s['result_hash'] for s in pack['steps']]
        # 别名入口可用
        alias = producer.call('branch-pack', demo=True)
        assert alias['format'] == BRANCH_FORMAT

        out_dir = Path(tempfile.mkdtemp(prefix='yunstep-branch-handover-'))
        pack_path = out_dir / 'yunstep-branch-pack-v2.json'
        pack_path.write_text(json.dumps(pack, ensure_ascii=False, indent=2), encoding='utf-8')
        assert json.loads(pack_path.read_text(encoding='utf-8'))['format'] == BRANCH_FORMAT
        return pack, {'format': pack['format'], 'quota': pack['quota'],
                      'steps': [s['id'] for s in pack['steps']],
                      'pack_file': str(pack_path)}
    finally:
        stop_server(http, thread)


def node_run(report, node_id):
    return next(node for node in report['tree'] if node['id'] == node_id)


def section_replay(pack):
    http, thread, receiver = start_server()
    try:
        report = receiver.call('handover-replay', pack=pack)
        assert report['ok'] and report['format'] == BRANCH_FORMAT
        assert report['nodes_total'] == 5 and report['steps_total'] == 4
        assert report['common_prefix'] == ['base']
        assert report['work'] == sum(node['candidate_work'] for node in report['tree']) == 3304
        assert report['work'] < report['quota']

        runs = {node['id']: node['run'] for node in report['tree']}
        assert len(set(runs.values())) == 5, '每个节点必须有独立运行句柄'
        for node in report['tree']:
            assert len(node['run']) == 32

        conv = report['convergence'][0]
        assert conv['intermediate_identical'] is False
        assert conv['final_content_identical'] is True and conv['final_equals_base'] is True
        dup_group = next(g for g in report['content_groups'] if g['identical'])
        assert [m['id'] for m in dup_group['nodes']] == ['base', 'a2', 'b2']
        dup_runs = [runs[m['id']] for m in dup_group['nodes']]
        assert len(set(dup_runs)) == 3, '同内容步骤在两条分支上仍要分别定位'

        # 每个节点都有独立句柄，且终点两步与基础运行内容一致、可逐页查阅
        base_page = receiver.call('relation', run=runs['base'], relation='emits', size=100)
        a2_page = receiver.call('relation', run=runs['a2'], relation='emits', size=100)
        b2_page = receiver.call('relation', run=runs['b2'], relation='emits', size=100)
        assert base_page['rows'] == a2_page['rows'] == b2_page['rows'] and base_page['total'] == 8

        a1_sync = receiver.call('probe', run=runs['a1'], relation='emits', row=['ridge', 'sync'])
        assert a1_sync['present'] is False, '甲侧失去递归根后 ridge/sync 应消失'
        b1_cold = receiver.call('probe', run=runs['b1'], relation='emits', row=['cold', 'sync'])
        assert b1_cold['present'] is True, '乙侧改接后 cold/sync 应新出现'
        for node_id in ('a2', 'b2'):
            probe = receiver.call('probe', run=runs[node_id], relation='emits', row=['ridge', 'sync'])
            assert probe['present'] and probe['round'] == 4
            proof = receiver.call('proof', run=runs[node_id], relation='emits',
                                  row=['ridge', 'sync'], nodes=12)
            assert proof['nodes'][0]['rule'] == 'pass_signal'
            assert any(n['kind'] == 'fact' or n['rule'] == 'seed_signal' for n in proof['nodes'])

        diverge = receiver.call('compare', left=runs['a1'], right=runs['b1'], relation='emits',
                                maximum=100)
        assert diverge['added_count'] == 8 and diverge['removed_count'] == 0 and diverge['shared_count'] == 4
        assert ['cold', 'sync'] in diverge['added']
        converge = receiver.call('compare', left=runs['a2'], right=runs['b2'], relation='emits')
        assert converge['added_count'] == 0 and converge['removed_count'] == 0 \
            and converge['shared_count'] == 8

        # 旧 replay 入口按格式分派 v2 包：同样整批原子复算并登记为新批次
        via_replay = receiver.call('replay', receipt=pack)
        assert via_replay['format'] == BRANCH_FORMAT and via_replay['batch'] != report['batch']
        assert via_replay['tree'][1]['run'] != report['tree'][1]['run']

        return {
            'total_candidate_work': report['work'], 'quota': report['quota'],
            'tree': [(n['id'], n['parent'], n['branch'], n['run'][:8], n['result_hash'][:12])
                     for n in report['tree']],
            'intermediate': {'a1': conv['intermediate']['alpha']['result_hash'][:12],
                             'b1': conv['intermediate']['beta']['result_hash'][:12]},
            'final_hashes_equal_base': conv['final_equals_base'],
            'identical_content_locations': {g['result_hash'][:12]: [m['id'] for m in g['nodes']]
                                            for g in report['content_groups'] if g['identical']},
            'a1_vs_b1_added': diverge['added_count'],
        }
    finally:
        stop_server(http, thread)


def section_failures(pack):
    cases = []

    def record(label, payload, expected_code, expected_step):
        assert payload['error'] == expected_code, payload
        assert payload.get('step') == expected_step, payload
        cases.append({'case': label, 'error': payload['error'], 'step': payload['step'],
                      'location': payload['location']})

    http, thread, receiver = start_server()
    try:
        bad = deepcopy(pack)
        next(s for s in bad['steps'] if s['id'] == 'b2')['parent'] = 'a1'
        record('wrong-parent-pointer', receiver.expect('parent_mismatch', 'handover-replay', pack=bad),
               'parent_mismatch', 'b2')

        bad = deepcopy(pack)
        next(s for s in bad['steps'] if s['id'] == 'a1')['changes'] = [
            {'op': 'remove', 'relation': 'source', 'row': ['hub', 'sync']},
            {'op': 'remove', 'relation': 'source', 'row': ['hub', 'sync']}]
        record('duplicate-target-in-batch',
               receiver.expect('invalid_input', 'handover-replay', pack=bad),
               'invalid_input', 'a1')

        bad = deepcopy(pack)
        next(s for s in bad['steps'] if s['id'] == 'a1')['changes'] = [
            {'op': 'add', 'relation': 'source', 'row': ['hub', 'timing']}]
        record('add-existing-row-conflict',
               receiver.expect('fact_conflict', 'handover-replay', pack=bad),
               'fact_conflict', 'a1')

        bad = deepcopy(pack)
        bad['quota'] = 700
        record('total-quota-exhausted-at-a1',
               receiver.expect('work_limit', 'handover-replay', pack=bad),
               'work_limit', 'a1')

        bad = deepcopy(pack)
        bad['quota'] = 100
        record('total-quota-exhausted-at-base',
               receiver.expect('work_limit', 'handover-replay', pack=bad),
               'work_limit', 'base')

        bad = deepcopy(pack)
        next(s for s in bad['steps'] if s['id'] == 'a2')['result_hash'] = '0' * 64
        record('result-fingerprint-tampered',
               receiver.expect('step_result_mismatch', 'handover-replay', pack=bad),
               'step_result_mismatch', 'a2')

        # 经旧 replay 入口提交坏包同样被拒并带步骤定位
        bad = deepcopy(pack)
        next(s for s in bad['steps'] if s['id'] == 'b1')['input_hash'] = '0' * 64
        record('legacy-replay-entry-dispatches-v2',
               receiver.expect('step_input_mismatch', 'replay', receipt=bad),
               'step_input_mismatch', 'b1')
    finally:
        stop_server(http, thread)

    # 进程内原子性：每种失败都不得登记任何批次或运行
    for label, mutate in [
        ('wrong-parent', lambda p: next(s for s in p['steps'] if s['id'] == 'b2').__setitem__('parent', 'a1')),
        ('batch-conflict', lambda p: next(s for s in p['steps'] if s['id'] == 'a1').__setitem__(
            'changes', [{'op': 'add', 'relation': 'source', 'row': ['hub', 'timing']}])),
        ('quota', lambda p: p.__setitem__('quota', 700)),
        ('tamper', lambda p: next(s for s in p['steps'] if s['id'] == 'a2').__setitem__('result_hash', '0' * 64)),
    ]:
        desk = Workbench()
        bad = deepcopy(pack)
        mutate(bad)
        try:
            desk.recover_handover(bad)
        except Problem as exc:
            assert exc.details.get('step')
            assert len(desk.handovers) == 0 and len(desk.runs) == 0, label
        else:
            raise AssertionError(f'{label} 应当失败')

    good_desk = Workbench()
    good_report = good_desk.recover_handover(deepcopy(pack))
    assert len(good_desk.handovers) == 1 and len(good_desk.runs) == 0
    assert all(good_desk.get_run(n['run']) is not None for n in good_report['tree'])
    return {'failures': cases, 'atomicity': '失败包零登记；成功包整批进入交接索引'}


def section_mirror():
    spec = demo_spec()
    same_change = [{'op': 'add', 'relation': 'path', 'row': ['hub', 'valley']}]
    pack = build_mirror_pack(spec['document'], same_change)
    http, thread, receiver = start_server()
    try:
        report = receiver.call('handover-replay', pack=pack)
        assert report['ok']
        ma = node_run(report, 'ma1')
        mb = node_run(report, 'mb1')
        assert ma['run'] != mb['run']
        assert ma['input_hash'] == mb['input_hash'] and ma['result_hash'] == mb['result_hash']
        group = next(g for g in report['content_groups'] if {m['id'] for m in g['nodes']} == {'ma1', 'mb1'})
        assert group['identical']
        pa = receiver.call('relation', run=ma['run'], relation='emits', size=100)
        pb = receiver.call('relation', run=mb['run'], relation='emits', size=100)
        assert pa['total'] == pb['total'] == 10 and pa['rows'] == pb['rows']
        assert ['valley', 'sync'] in pa['rows']
        assert [n['id'] for n in report['tree']] == ['base', 'ma1', 'mb1']
        return {'identical_step_ids': ['ma1', 'mb1'], 'distinct_runs': [ma['run'][:8], mb['run'][:8]],
                'same_result_hash': ma['result_hash'][:12], 'emits_total': pa['total'],
                'note': '变更内容与结果内容完全相同的两步仍分属两条分支、各有父子位置和运行句柄'}
    finally:
        stop_server(http, thread)


def build_mirror_pack(document, same_change):
    from yunstep.branches import build_handover
    return build_handover(document, [
        {'id': 'mirror-a', 'label': '镜像分支甲', 'steps': [
            {'id': 'ma1', 'label': '两条分支提交完全相同的变更', 'changes': deepcopy(same_change)}]},
        {'id': 'mirror-b', 'label': '镜像分支乙', 'steps': [
            {'id': 'mb1', 'label': '两条分支提交完全相同的变更', 'changes': deepcopy(same_change)}]},
    ], quota=50000)


def section_legacy():
    spec = demo_spec()
    http, thread, producer = start_server()
    try:
        run = producer.call('execute', document=spec['document'])
        token = producer.call('receipt', run=run['run'])
        assert token['format'] == 'yunstep-receipt:v1'
        assert token['input_hash'] == run['input_hash'] and token['result_hash'] == run['result_hash']

        fresh_http, fresh_thread, receiver = start_server()
        try:
            receiver.expect('unknown_run', 'receipt', run=run['run'])
            check = receiver.call('replay', receipt=token)
            assert check['run'] != run['run'] and check['result_hash'] == run['result_hash']
            edited = deepcopy(token)
            edited['document']['facts']['offline'].append(['hub'])
            receiver.expect('input_mismatch', 'replay', receipt=edited)
            receiver.expect('result_mismatch', 'replay',
                            receipt={**token, 'result_hash': '0' * 64})
        finally:
            stop_server(fresh_http, fresh_thread)
        return {'format': token['format'], 'replayed_result_hash': check['result_hash'][:12],
                'tamper_paths': ['document.facts.offline', 'result_hash']}
    finally:
        stop_server(http, thread)


WORKFLOWS = {'build': lambda: section_build()[1],
             'replay': lambda: section_replay(section_build()[0]),
             'failures': lambda: section_failures(section_build()[0]),
             'mirror': section_mirror,
             'legacy': section_legacy}


def main():
    parser = argparse.ArgumentParser(description='演示分支修订交接凭证 v2')
    parser.add_argument('workflow', choices=[*WORKFLOWS, 'all'])
    args = parser.parse_args()
    if args.workflow == 'all':
        pack, build_summary = section_build()
        print('build', json.dumps(build_summary, ensure_ascii=False))
        print('replay', json.dumps(section_replay(pack), ensure_ascii=False))
        print('failures', json.dumps(section_failures(pack), ensure_ascii=False))
        print('mirror', json.dumps(section_mirror(), ensure_ascii=False))
        print('legacy', json.dumps(section_legacy(), ensure_ascii=False))
        print('BRANCH_HANDOVER_ALL_OK')
    else:
        print(args.workflow, json.dumps(WORKFLOWS[args.workflow](), ensure_ascii=False))


if __name__ == '__main__':
    main()
