"""定向绑定批次的端到端核验（经实际 HTTP 服务，与浏览器同一计算路径）。

本脚本构造 ``examples.batch_scene`` 的同一份输入（根可达长链 + 无关大扇出 +
两个共享中间工作的目标 + 无根环），自动选取一个“完整执行必然失败”的候选额度，
然后核验：

1. 低额度整批返回三类结论：依据充分的目标 ``complete``（全部匹配 + 逐行见证与
   完整证明图）、确无匹配的目标 ``absent``（含封闭层收敛凭证）、额度未覆盖的
   扇出目标 ``incomplete``；
2. 额度是整批共享的单一计量（``billing.work <= limit``，截止点位于指定层）；
   两个共享目标确实复用同一中间关系；
3. 同一额度下只查主目标的批次把无关扇出排除在作用域外，全部收敛；
4. 高额度批次全部完成，且每个目标的匹配都能与高额度完整运行的关系分页切片
   逐行核对，链上目标的证明图与 ``proof`` 动作结果逐节点一致；高额度批次的
   作用域结果指纹与完整运行相同（本场景全目标覆盖整份文档）。

用法：``python3 -m examples.batch_demo``（可选 ``--low-limit N``、
``--high-limit N``、``--emit-requests DIR``）。全部断言通过时打印
``BATCH_DEMO_OK`` 并以 0 退出。
"""
import argparse
import json
import sys
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from examples.batch_scene import (
    ALL_TARGET_IDS,
    PRIMARY_TARGET_IDS,
    build_scene,
    build_targets,
    reachable_chain_sites,
)
from yunstep.httpd import server

HIGH_LIMIT = 2_000_000
PROOF_NODES = 300


class Desk:
    def __init__(self, port):
        self.url = f'http://127.0.0.1:{port}'

    def call(self, action, **data):
        request = Request(
            f'{self.url}/api/yunstep/{action}',
            json.dumps(data, ensure_ascii=False).encode('utf-8'),
            {'Content-Type': 'application/json'},
        )
        with urlopen(request, timeout=60) as response:
            return json.load(response)

    def expect_error(self, code, action, **data):
        try:
            self.call(action, **data)
        except HTTPError as error:
            payload = json.load(error)
            assert payload.get('error') == code, payload
            return payload
        raise AssertionError(f'{action} 应拒绝 {code}')


class Report:
    def __init__(self):
        self.checks = []

    def check(self, name, condition, detail=None):
        if not condition:
            raise AssertionError(f'核验失败：{name}；明细：{json.dumps(detail, ensure_ascii=False)[:800]}')
        self.checks.append({'name': name, 'ok': True, 'detail': detail})

    def as_dict(self, **extra):
        return {'ok': True, 'check_count': len(self.checks), 'checks': self.checks, **extra}


def relation_slice(desk, run_key, relation, cache):
    if relation not in cache:
        rows = []
        offset = 0
        while True:
            page = desk.call('relation', run=run_key, relation=relation, offset=offset, size=100)
            rows.extend(page['rows'])
            if page['next'] is None:
                break
            offset = page['next']
        cache[relation] = rows
    return cache[relation]


def run_demo(args):
    scene = build_scene(chain=args.chain, fan=args.fan, fan_caps=args.fan_caps,
                        outage=args.outage)
    targets = build_targets()
    report = Report()
    metrics = {'scene': {'chain': args.chain, 'fan': args.fan,
                         'fan_caps': args.fan_caps, 'outage': args.outage,
                         'document_bytes': len(json.dumps(scene, ensure_ascii=False).encode())}}

    with server('127.0.0.1', args.port) as httpd:
        thread = Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        desk = Desk(httpd.server_port)
        try:
            # ---- 0. 编译计划：分层符合设计 -------------------------------------
            plan = desk.call('plan', document=scene)
            levels = {entry['name']: entry['stratum'] for entry in plan['relations']}
            report.check('plan_strata',
                         levels['fwide'] == 3 and levels['cquiet'] == 2
                         and levels['ccan'] == 1 and levels['loop'] == 0
                         and levels['cawake'] == 1,
                         {name: levels[name] for name in sorted(levels)})

            # ---- 1. 高额度完整运行：取得真实工作量与切片基准 --------------------
            full = desk.call('execute', document=scene, limit=args.high_limit)
            full_work = full['work']
            assert sum(entry['work'] for entry in full['rounds']) == full_work
            stage_work = {}
            for entry in full['rounds']:
                stage_work[entry['stratum']] = stage_work.get(entry['stratum'], 0) + entry['work']
            through_stage2 = sum(work for stage, work in stage_work.items() if stage <= 2)
            stage3_work = stage_work.get(3, 0)
            low_limit = args.low_limit or through_stage2 + int(stage3_work * 0.45)
            metrics.update({'full_work': full_work, 'stage_work': stage_work,
                            'through_stage2_work': through_stage2,
                            'stage3_work': stage3_work, 'low_limit': low_limit,
                            'full_result_hash': full['result_hash']})
            report.check('quota_sits_between_early_close_and_full_convergence',
                         through_stage2 < low_limit < full_work,
                         {'through_stage2': through_stage2, 'low': low_limit,
                          'full': full_work})

            # ---- 2. 同一额度下完整执行确实失败 --------------------------------
            failure = desk.expect_error('work_limit', 'execute', document=scene, limit=low_limit)
            report.check('full_execute_fails_at_chosen_quota',
                         failure['error'] == 'work_limit', failure)

            # ---- 3. 低额度整批：三类结论 + 整批计费 ---------------------------
            low = desk.call('batch', document=scene, targets=targets, limit=low_limit,
                            proof_nodes=PROOF_NODES, proof_match_cap=64)
            low_by_id = {item['id']: item for item in low['targets']}
            metrics['low_batch'] = {'work': low['work'], 'cutoff': low['cutoff'],
                                    'summary': low['summary'],
                                    'target_status': {tid: low_by_id[tid]['status']
                                                      for tid in ALL_TARGET_IDS}}
            report.check('low_batch_single_shared_meter',
                         low['billing']['limit'] == low_limit and low['work'] <= low_limit
                         and low['billing']['work'] == low['work']
                         and sum(entry['work'] for entry in low['rounds'])
                         + (low['cutoff']['round_work'] if low['cutoff'] else 0)
                         == low['work'],
                         {'billing': low['billing'],
                          'journal_work_sum': sum(e['work'] for e in low['rounds']),
                          'cutoff_round_work': low['cutoff'] and low['cutoff']['round_work']})
            report.check('low_batch_cutoff_in_fan_stage',
                         low['cutoff'] is not None and low['cutoff']['reason'] == 'work_limit'
                         and low['cutoff']['stage'] == 3, low['cutoff'])
            report.check('low_batch_three_outcomes',
                         low['summary'] == {'targets': 9, 'complete': 4,
                                            'absent': 3, 'incomplete': 2},
                         low['summary'])

            expected_sites = reachable_chain_sites(args.outage)
            expected_sync = [[site, 'sync'] for site in expected_sites]
            expected_tilt = [[site, 'tilt'] for site in expected_sites]
            report.check('chain_site_binding_returns_all_caps',
                         low_by_id['site-mid-c10']['status'] == 'complete'
                         and low_by_id['site-mid-c10']['matches']
                         == [['k10', 'sync'], ['k10', 'tilt']],
                         low_by_id['site-mid-c10']['matches'])
            report.check('capability_binding_returns_all_sites',
                         low_by_id['cap-sync']['status'] == 'complete'
                         and low_by_id['cap-sync']['match_count'] == len(expected_sync)
                         and low_by_id['cap-sync']['matches'] == expected_sync
                         and low_by_id['cap-tilt']['matches'] == expected_tilt,
                         {'sync': low_by_id['cap-sync']['matches'],
                          'expected': expected_sync})
            report.check('downstream_site_after_outage_confirmed_absent',
                         low_by_id['site-down-c25']['status'] == 'absent'
                         and low_by_id['site-down-c25']['matches'] == []
                         and low_by_id['site-down-c25']['absence']['confirmed']
                         and bool(low_by_id['site-down-c25']['absence']['stage_rounds']),
                         low_by_id['site-down-c25'].get('absence'))
            report.check('negative_layer_quiet_absent_for_heard_site',
                         low_by_id['quiet-c10']['status'] == 'absent'
                         and low_by_id['quiet-c10']['matches'] == [],
                         low_by_id['quiet-c10'])
            quiet25 = low_by_id['quiet-c25']
            report.check('negative_layer_match_carries_verified_absence_witness',
                         quiet25['status'] == 'complete' and quiet25['matches'] == [['k25']]
                         and quiet25['witnesses'][0]['rule'] == 'chain_quiet'
                         and quiet25['witnesses'][0]['absent']
                         == [{'relation': 'cheard', 'row': ['k25']}],
                         quiet25['witnesses'])
            cycle = low_by_id['cycle-lx']
            report.check('rootless_cycle_confirmed_absent',
                         cycle['status'] == 'absent' and cycle['matches'] == []
                         and cycle['absence']['confirmed']
                         and cycle['work_to_close'] == 0, cycle)
            for fan_id in ('fan-root', 'fan-cap0'):
                fan_target = low_by_id[fan_id]
                report.check(f'{fan_id}_explicitly_incomplete',
                             fan_target['status'] == 'incomplete'
                             and fan_target['resolved'] is False
                             and fan_target['reason'] == 'work_limit'
                             and fan_target['match_count'] == 0, fan_target)

            mid = low_by_id['site-mid-c10']
            report.check('chain_matches_have_full_verifiable_proofs',
                         len(mid['proofs']) == 2
                         and all(not graph['proof']['truncated']
                                 and graph['proof']['nodes'][0]['rule']
                                 in ('chain_seed_cap', 'chain_spread_cap')
                                 for graph in mid['proofs'])
                         and all(witness is not None for witness in mid['witnesses']),
                         [{'row': g['row'], 'nodes': len(g['proof']['nodes']),
                           'truncated': g['proof']['truncated']} for g in mid['proofs']])

            sharing = {entry['relation']: entry for entry in low['sharing']}
            can_share = sharing['ccan']
            report.check('two_targets_share_intermediate_work',
                         {'site-mid-c10', 'cap-sync'} <= set(can_share['served_targets'])
                         and can_share['rows'] == 38
                         and all(sharing[name]['served_targets'] for name in
                                 ('cawake', 'clink', 'cseed')),
                         can_share)
            closures = low['scope']['target_closures']
            report.check('sharing_pair_same_chain_closure',
                         set(closures['site-mid-c10']) == set(closures['cap-sync'])
                         and {'ccan', 'clink', 'cawake', 'cseed'}
                         <= set(closures['site-mid-c10']), closures)

            # ---- 4. 同额度只查主目标：无关大扇出被作用域排除，整批收敛 ----------
            primary_targets = [item for item in targets if item['id'] in PRIMARY_TARGET_IDS]
            primary = desk.call('batch', document=scene, targets=primary_targets,
                                limit=low_limit, proof_nodes=PROOF_NODES, proof_match_cap=64)
            primary_by_id = {item['id']: item for item in primary['targets']}
            metrics['primary_low_batch'] = {'work': primary['work'],
                                           'summary': primary['summary'],
                                           'scope_relations': primary['scope']['relations']}
            report.check('primary_only_batch_converges_at_same_quota',
                         primary['completed'] and primary['cutoff'] is None
                         and primary['work'] < low_limit
                         and sum(e['work'] for e in primary['rounds']) == primary['work'],
                         {'work': primary['work'], 'limit': low_limit})
            report.check('primary_only_summary',
                         primary['summary'] == {'targets': 7, 'complete': 4,
                                                'absent': 3, 'incomplete': 0},
                         primary['summary'])
            scope_names = set(primary['scope']['relations'])
            fan_names = {'fsite', 'flink', 'fseed', 'foff', 'falive', 'fcount',
                         'flock', 'fwide'}
            report.check('unrelated_fanout_excluded_from_targeted_scope',
                         not (scope_names & fan_names) and {'loop', 'cedge'} <= scope_names
                         and {'ccan', 'cquiet'} <= scope_names, sorted(scope_names))
            for tid in PRIMARY_TARGET_IDS:
                report.check(f'low_result_stable_between_scopes:{tid}',
                              primary_by_id[tid]['matches'] == low_by_id[tid]['matches']
                              and primary_by_id[tid]['status'] == low_by_id[tid]['status'],
                              tid)

            # ---- 5. 高额度整批：全部完成且与完整运行切片核对 -------------------
            high = desk.call('batch', document=scene, targets=targets,
                             limit=args.high_limit, proof_nodes=PROOF_NODES,
                             proof_match_cap=200)
            high_by_id = {item['id']: item for item in high['targets']}
            metrics['high_batch'] = {'work': high['work'], 'summary': high['summary'],
                                     'scope_result_hash': high.get('scope_result_hash')}
            report.check('high_batch_all_targets_resolved',
                         high['completed'] and high['summary']['incomplete'] == 0
                         and high['summary']['absent'] == 3, high['summary'])
            report.check('high_batch_work_matches_full_run',
                         high['work'] == full_work, {'batch': high['work'], 'full': full_work})
            report.check('high_batch_scope_fingerprint_matches_full_run',
                         high.get('scope_result_hash') == full['result_hash'],
                         {'batch': high.get('scope_result_hash'),
                          'full': full['result_hash']})

            slice_cache = {}
            for target in high['targets']:
                all_rows = relation_slice(desk, full['run'], target['relation'], slice_cache)
                column_names = [column['name'] for column in target['columns']]
                expected = []
                for row in all_rows:
                    if all(row[column_names.index(binding['field'])] == binding['value']
                           for binding in target['bindings']):
                        expected.append(row)
                report.check(f'slice_crosscheck:{target["id"]}',
                             target['matches'] == expected
                             and target['match_count'] == len(expected),
                             {'target': target['id'], 'batch': target['match_count'],
                              'full_slice': len(expected)})

            # 链上每个已返回匹配的证明图与完整运行的 proof 动作逐节点一致。
            proof_checked = 0
            for tid in ('site-mid-c10', 'cap-sync', 'cap-tilt', 'quiet-c25'):
                target = high_by_id[tid]
                for graph in target['proofs']:
                    proof = desk.call('proof', run=full['run'],
                                      relation=target['relation'], row=graph['row'],
                                      nodes=PROOF_NODES)
                    report.check(f'proof_crosscheck:{tid}:{graph["row"]}',
                                 proof == graph['proof'],
                                 {'row': graph['row'],
                                  'batch_nodes': len(graph['proof']['nodes']),
                                  'full_nodes': len(proof['nodes'])})
                    proof_checked += 1
            metrics['proof_graphs_crosschecked'] = proof_checked

            fan_row = high_by_id['fan-root']['matches'][0]
            fan_proof = desk.call('proof', run=full['run'], relation='fwide',
                                  row=fan_row, nodes=PROOF_NODES)
            report.check('fan_match_proof_verifiable_in_full_run',
                         fan_proof['nodes'][0]['rule'] == 'fan_wide'
                         and not fan_proof['truncated']
                         and any(item['relation'] == 'flock'
                                 for node in fan_proof['nodes']
                                 for item in node.get('absent', [])),
                         {'row': fan_row, 'root_rule': fan_proof['nodes'][0].get('rule')})

            # ---- 6. 可选：落盘低/高额度批次请求，供 CLI 复算 -------------------
            emitted = []
            if args.emit_requests:
                out_dir = Path(args.emit_requests)
                out_dir.mkdir(parents=True, exist_ok=True)
                for name, limit, cap in (('batch_request_low.json', low_limit, 64),
                                         ('batch_request_high.json', args.high_limit, 200)):
                    path = out_dir / name
                    path.write_text(json.dumps(
                        {'document': scene, 'targets': targets, 'limit': limit,
                         'proof_nodes': PROOF_NODES, 'proof_match_cap': cap},
                        ensure_ascii=False, indent=2), encoding='utf-8')
                    emitted.append(str(path))
            metrics['emitted_requests'] = emitted

        finally:
            httpd.shutdown()
            thread.join()

    return report.as_dict(metrics=metrics)


def main(argv=None):
    parser = argparse.ArgumentParser(description='核验定向绑定批次场景与跨运行切片一致性')
    parser.add_argument('--port', type=int, default=0, help='回环端口，0 为随机端口')
    parser.add_argument('--low-limit', type=int, default=None,
                        help='失败候选额度；默认按高额度完整运行的层工作量自动选取')
    parser.add_argument('--high-limit', type=int, default=HIGH_LIMIT)
    parser.add_argument('--chain', type=int, default=build_scene.__defaults__[0])
    parser.add_argument('--fan', type=int, default=build_scene.__defaults__[1])
    parser.add_argument('--fan-caps', type=int, default=build_scene.__defaults__[2])
    parser.add_argument('--outage', type=int, default=build_scene.__defaults__[3])
    parser.add_argument('--emit-requests', default=None,
                        help='把低/高额度批次请求 JSON 写入该目录（可交 python3 -m yunstep.batch）')
    args = parser.parse_args(argv)
    try:
        result = run_demo(args)
    except AssertionError as error:
        print(json.dumps({'ok': False, 'error': str(error)}, ensure_ascii=False, indent=2),
              file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print('BATCH_DEMO_OK', flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
